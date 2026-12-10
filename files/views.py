import re
import uuid
from datetime import timedelta
from io import BytesIO

from cryptography.exceptions import InvalidTag
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.hashers import make_password
from django.db import DatabaseError, IntegrityError, transaction
from django.http import FileResponse, Http404, HttpResponse, HttpResponseRedirect
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .forms import (
    DeleteAccountForm, FileUploadForm, ProfilePictureForm, RegistrationForm, ShareForm, SignInForm,
)
from .models import Activity, EncryptedObject, LoginEmail, ProfilePicture, Share, UploadedFile
from .security import (
    TOKEN_LENGTH, decrypt, logger, record_request, save_encrypted, seal, share_token, token_digest, unseal,
)


def throttled():
    return HttpResponse("Too many requests. Try again shortly.", status=429, headers={"Retry-After": "60"})


@require_http_methods(["GET", "POST"])
def register(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = RegistrationForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        try:
            with transaction.atomic():
                user = get_user_model().objects.create_user(
                    username=f"ef-{uuid.uuid4().hex}", email=form.cleaned_data["email"],
                    password=form.cleaned_data["password"],
                )
                LoginEmail.objects.create(email=user.email, user=user)
        except IntegrityError:
            if not LoginEmail.objects.filter(pk=form.cleaned_data["email"]).exists():
                raise
            form.add_error("email", "This email address is already registered.")
        else:
            login(request, user)
            return redirect("dashboard")
    return render(request, "files/register.html", {"form": form})


@require_http_methods(["GET", "POST"])
def sign_in(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = SignInForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        if not record_request(request, "login", settings.LOGIN_ATTEMPTS_PER_MINUTE):
            logger.warning("Login rate limit reached")
            return throttled()
        if form.is_valid():
            identity = LoginEmail.objects.select_related("user").filter(pk=form.cleaned_data["email"]).first()
            password = form.cleaned_data["password"]
            if identity:
                user = authenticate(request, username=identity.user.username, password=password)
                if user is not None:
                    login(request, user)
                    return redirect("dashboard")
            else:
                make_password(password)
        logger.warning("Login denied")
        # Never echo submitted credentials or disclose field-specific authentication errors.
        return render(request, "files/login.html", {
            "form": SignInForm(), "error": "Invalid email or password.",
        }, status=400)
    return render(request, "files/login.html", {"form": form})


def owner_file(request, file_id):
    upload = UploadedFile.objects.filter(pk=file_id, owner=request.user).first()
    if upload is None:
        logger.warning("Private file access denied")
        raise Http404
    return upload


def log_activity(upload, kind):
    Activity.objects.create(owner_id=upload.owner_id, filename=upload.display_name, kind=kind)


@login_required
@require_safe
def dashboard(request):
    uploads = UploadedFile.objects.filter(owner=request.user).order_by("-uploaded_at", "-pk")
    return render(request, "files/dashboard.html", {"files": uploads})


@login_required
@require_http_methods(["GET", "POST"])
def upload_file(request):
    if request.method == "POST":
        form = FileUploadForm(request.POST, request.FILES)
        if getattr(request, "upload_too_large", False):
            form.add_error("file", "The file exceeds the upload limit.")
        if form.is_valid():
            source = form.cleaned_data["file"]
            try:
                with transaction.atomic():
                    upload = UploadedFile.objects.create(
                        owner=request.user, original_name=source.name, size=source.size,
                    )
                    save_encrypted(upload, source.read())
                    log_activity(upload, Activity.Kind.UPLOAD)
            except DatabaseError:
                logger.warning("Upload could not be stored")
                form.add_error(None, "The upload could not be saved. Try again.")
            else:
                messages.success(request, "File encrypted and uploaded.")
                return redirect("dashboard")
    else:
        form = FileUploadForm()
    return render(request, "files/upload.html", {"form": form, "max_bytes": settings.MAX_UPLOAD_BYTES})


def verified_contents(upload):
    try:
        return decrypt(upload.encrypted)
    except (EncryptedObject.DoesNotExist, InvalidTag, ValueError):
        logger.warning("Encrypted file unavailable")
        raise Http404("File unavailable") from None


def attachment(upload, plaintext):
    return FileResponse(
        BytesIO(plaintext), as_attachment=True, filename=upload.display_name,
        content_type="application/octet-stream",
    )


@login_required
@require_safe
def download_file(request, file_id):
    upload = owner_file(request, file_id)
    response = attachment(upload, verified_contents(upload))
    if request.method == "GET":
        log_activity(upload, Activity.Kind.DOWNLOAD)
    return response


@login_required
@require_safe
def delete_confirm(request, file_id):
    return render(request, "files/delete.html", {"upload": owner_file(request, file_id)})


@login_required
@require_POST
def delete_file(request, file_id):
    with transaction.atomic():
        upload = owner_file(request, file_id)
        if upload.file:
            messages.error(request, "Ask the operator to convert this legacy upload before deleting it.")
        else:
            log_activity(upload, Activity.Kind.DELETE)
            upload.delete()
            messages.success(request, "File deleted.")
    return redirect("dashboard")


@login_required
@require_http_methods(["GET", "POST"])
def manage_shares(request, file_id):
    upload = owner_file(request, file_id)
    receipt_key = f"created_share_{upload.pk}"
    link = None
    if request.method == "GET":
        form = ShareForm(initial={"creation_key": uuid.uuid4()})
        share_id = request.session.pop(receipt_key, None)
        if share_id is not None:
            share = upload.shares.filter(pk=share_id).first()
            if share:
                token = share_token(upload.pk, share.creation_key)
                if token_digest(token) == share.token_digest:
                    link = request.build_absolute_uri(reverse("shared")) + "#" + token
    else:
        form = ShareForm(request.POST)
        if form.is_valid():
            if upload.file or not EncryptedObject.objects.filter(upload=upload).exists():
                form.add_error(None, "This file is unavailable for sharing.")
            else:
                creation_key = form.cleaned_data["creation_key"]
                now = timezone.now()
                active = upload.shares.active(now)
                share = None
                try:
                    with transaction.atomic():
                        upload.shares.filter(
                            occupies_active_slot=True, expires_at__lte=now,
                        ).update(occupies_active_slot=False)
                        if not active.exists() and not upload.shares.filter(creation_key=creation_key).exists():
                            share = Share.objects.create(
                                upload=upload, creation_key=creation_key, occupies_active_slot=True,
                                token_digest=token_digest(share_token(upload.pk, creation_key)),
                                expires_at=now + timedelta(minutes=form.cleaned_data["duration"]),
                                one_time=form.cleaned_data["one_time"],
                            )
                            log_activity(upload, Activity.Kind.SHARE)
                except IntegrityError:
                    if not (active.exists() or upload.shares.filter(creation_key=creation_key).exists()):
                        raise
                    share = None
                if share is not None:
                    request.session[receipt_key] = share.pk
                return HttpResponseRedirect(reverse("shares", args=[upload.pk]), status=303)
    return render(request, "files/shares.html", {
        "upload": upload, "form": form, "link": link,
        "shares": upload.shares.order_by("-created_at", "-pk"),
        "active_count": upload.shares.active(timezone.now()).count(),
    })


@login_required
@require_POST
def revoke_share(request, file_id, share_id):
    with transaction.atomic():
        upload = owner_file(request, file_id)
        shares = upload.shares.filter(pk=share_id)
        if not shares.exists():
            logger.warning("Share management denied")
            raise Http404
        if shares.filter(revoked_at__isnull=True).update(
            revoked_at=timezone.now(), occupies_active_slot=False,
        ):
            log_activity(upload, Activity.Kind.REVOKE)
    return redirect("shares", file_id=file_id)


@require_http_methods(["GET", "POST"])
def shared_download(request):
    if request.method == "GET":
        return render(request, "files/shared.html")
    if not record_request(request, "share", settings.SHARE_ATTEMPTS_PER_MINUTE):
        logger.warning("Share rate limit reached")
        return throttled()
    token = request.POST.get("token", "")
    if re.fullmatch(r"[A-Za-z0-9_-]{%d}" % TOKEN_LENGTH, token):
        share = Share.objects.active(timezone.now()).select_related("upload").filter(
            token_digest=token_digest(token),
        ).first()
        if share:
            try:
                plaintext = verified_contents(share.upload)
                with transaction.atomic():
                    if share.one_time:
                        now = timezone.now()
                        claimed = Share.objects.active(now).filter(pk=share.pk).update(
                            used_at=now, occupies_active_slot=False,
                        )
                        if not claimed:
                            raise Http404
                    log_activity(share.upload, Activity.Kind.SHARED_DOWNLOAD)
                return attachment(share.upload, plaintext)
            except Http404:
                pass
    logger.warning("Shared download denied")
    return render(request, "files/shared.html", {"denied": True}, status=404)


@login_required
@require_safe
def activity(request):
    events = Activity.objects.filter(owner=request.user).order_by("-timestamp", "-pk")[:100]
    return render(request, "files/activity.html", {"events": events})


@login_required
@require_http_methods(["GET", "POST"])
def clear_activity(request):
    if request.method == "POST":
        Activity.objects.filter(owner=request.user).delete()
        messages.success(request, "Your activity history was cleared.")
        return redirect("activity")
    return render(request, "files/clear_activity.html")


@login_required
@require_safe
def share_links(request):
    shares = Share.objects.filter(upload__owner=request.user).select_related("upload")
    return render(request, "files/share_links.html", {
        "shares": shares.order_by("-created_at", "-pk"),
    })


def picture_context(user_id, source=False):
    label = "profile-picture-source" if source else "profile-picture"
    return f"encryptfs:{label}:v1:{user_id}".encode("ascii")


def picture_source(picture):
    if picture.source_payload:
        return unseal(picture.source_payload, picture_context(picture.user_id, source=True))
    return unseal(picture.payload, picture_context(picture.user_id))


def save_profile_picture(request, form):
    user_id = request.user.pk
    source = form.cleaned_data["photo"]
    if source is not None:
        ProfilePicture.objects.update_or_create(
            user=request.user,
            defaults={
                "payload": seal(form.cropped_photo(source), picture_context(user_id)),
                "source_payload": seal(source, picture_context(user_id, source=True)),
                "source_revision": uuid.uuid4(),
                "crop_settings": form.crop_settings(),
            },
        )
        return True

    pictures = ProfilePicture.objects.filter(user_id=user_id, source_revision=form.cleaned_data["saved_source"])
    picture = pictures.first()
    if picture is not None:
        try:
            source = picture_source(picture)
            payload = seal(form.cropped_photo(source), picture_context(user_id))
        except (InvalidTag, OSError, ValueError):
            logger.warning("Profile photo source unavailable")
        else:
            if pictures.update(
                payload=payload,
                source_payload=picture.source_payload or seal(source, picture_context(user_id, source=True)),
                crop_settings=form.crop_settings(),
            ):
                return True

    form.add_error(None, "The saved photo could not be cropped. Reload the page or choose a new photo.")
    return False


@login_required
@require_http_methods(["GET", "POST"])
def account(request):
    if request.method == "POST":
        form = ProfilePictureForm(request.POST, request.FILES)
        if getattr(request, "upload_too_large", False):
            form.add_error("photo", "The photo exceeds the upload limit.")
        if form.is_valid() and save_profile_picture(request, form):
            messages.success(request, "Profile photo updated.")
            return redirect("account")
    else:
        form = ProfilePictureForm()

    saved_photo = ProfilePicture.objects.filter(user=request.user).values("source_revision", "crop_settings").first()
    return render(request, "files/account.html", {"form": form, "saved_photo": saved_photo})


@login_required
@require_safe
def profile_picture(request, source=False):
    pictures = ProfilePicture.objects.filter(user=request.user)
    if not source:
        pictures = pictures.only("payload")
    picture = pictures.first()
    if picture is None:
        raise Http404
    try:
        png = picture_source(picture) if source else unseal(picture.payload, picture_context(request.user.pk))
    except (InvalidTag, ValueError):
        logger.warning("Profile photo unavailable")
        raise Http404 from None
    return HttpResponse(
        png, content_type="image/png", headers={"Cross-Origin-Resource-Policy": "same-origin"},
    )


@login_required
@require_POST
def remove_profile_picture(request):
    ProfilePicture.objects.filter(user=request.user).delete()
    messages.success(request, "Profile photo removed.")
    return redirect("account")


@login_required
@require_http_methods(["GET", "POST"])
def delete_account(request):
    has_legacy_uploads = UploadedFile.objects.filter(owner=request.user).exclude(file="").exists()
    form = DeleteAccountForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and not has_legacy_uploads:
        if not record_request(request, "delete-account", settings.LOGIN_ATTEMPTS_PER_MINUTE):
            logger.warning("Account deletion rate limit reached")
            return throttled()
        if form.is_valid():
            if not request.user.check_password(form.cleaned_data["password"]):
                logger.warning("Account deletion password check denied")
                form.add_error("password", "Incorrect password.")
            else:
                try:
                    with transaction.atomic():
                        get_user_model().objects.filter(pk=request.user.pk).delete()
                except DatabaseError:
                    logger.warning("Account could not be deleted")
                    form.add_error(None, "The account could not be deleted. Try again.")
                else:
                    logout(request)
                    messages.success(request, "Your account was deleted.")
                    return redirect("login")
    return render(request, "files/delete_account.html", {
        "form": form, "has_legacy_uploads": has_legacy_uploads,
    })
