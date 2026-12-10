import hashlib
import secrets
from datetime import timedelta
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image, PngImagePlugin

from .models import Activity, EncryptedObject, LoginEmail, ProfilePicture, Share, UploadedFile
from .security import decrypt

PASSWORD = "Reviewer-synthetic-passphrase-902"
DATA = b"<!doctype html><title>Synthetic fixture</title>\x00\xff"
FILENAME = "résumé.html"


@override_settings(
    SECURE_SSL_REDIRECT=False,
    SESSION_COOKIE_SECURE=False,
    CSRF_COOKIE_SECURE=False,
    FILE_ENCRYPTION_KEY=secrets.token_bytes(32),
)
class MilestoneTests(TestCase):
    def setUp(self):
        self.storage = TemporaryDirectory()
        self.addCleanup(self.storage.cleanup)
        storage_settings = override_settings(MEDIA_ROOT=self.storage.name)
        storage_settings.enable()
        self.addCleanup(storage_settings.disable)

        self.users = get_user_model()
        self.owner = self.users.objects.create_user("owner", email="owner@example.test", password=PASSWORD)
        self.other = self.users.objects.create_user("other")
        LoginEmail.objects.create(user=self.owner, email=self.owner.email)
        self.client.force_login(self.owner)
        self.recipient = Client()

    def upload(self, name=FILENAME, data=DATA):
        response = self.client.post(reverse("upload"), {"file": SimpleUploadedFile(name, data)})
        self.assertRedirects(response, reverse("dashboard"))
        return UploadedFile.objects.latest("pk")

    def share(self, upload, *, one_time=False):
        route = reverse("shares", args=[upload.pk])
        creation_key = self.client.get(route).context["form"]["creation_key"].value()
        data = {"duration": 15, "creation_key": creation_key}
        if one_time:
            data["one_time"] = "on"
        submitted = self.client.post(route, data)
        self.assertRedirects(submitted, route, status_code=303, fetch_redirect_response=False)
        response = self.client.get(route)
        token = response.context["link"].split("#", 1)[1]
        self.assertContains(response, token)
        self.assertIn("no-store", response["Cache-Control"])
        share = upload.shares.latest("pk")
        self.assertEqual(share.token_digest, hashlib.sha256(token.encode()).hexdigest())
        self.assertNotContains(self.client.get(reverse("shares", args=[upload.pk])), token)
        return share, token

    def test_registration_login_and_logout(self):
        response = self.recipient.post(reverse("register"), {
            "email": "NEW@Example.test", "password": PASSWORD, "confirm_password": PASSWORD,
        })
        self.assertRedirects(response, reverse("dashboard"))
        identity = LoginEmail.objects.get(pk="new@example.test")
        self.assertTrue(identity.user.check_password(PASSWORD))
        self.assertNotEqual(identity.user.password, PASSWORD)
        self.assertEqual(self.recipient.get(reverse("logout")).status_code, 405)
        self.assertRedirects(self.recipient.post(reverse("logout")), reverse("login"))
        self.assertRedirects(self.recipient.post(reverse("login"), {
            "email": "NEW@example.test", "password": PASSWORD,
        }), reverse("dashboard"))

    def test_registration_validation(self):
        for email, password, expected in [
            ("OWNER@example.test", PASSWORD, "already registered"),
            ("invalid", PASSWORD, "Enter a valid email address"),
            ("new@example.test", "123", "too short"),
        ]:
            with self.subTest(email=email):
                response = self.recipient.post(reverse("register"), {
                    "email": email, "password": password, "confirm_password": password,
                })
                self.assertContains(response, expected)
        self.assertEqual(self.users.objects.count(), 2)

    def test_private_routes_require_authentication(self):
        for name, args, method in [
            ("dashboard", [], "get"), ("activity", [], "get"), ("upload", [], "post"),
            ("share_links", [], "get"), ("clear_activity", [], "get"), ("clear_activity", [], "post"),
            ("delete_account", [], "get"), ("delete_account", [], "post"),
            ("download", [1], "get"), ("delete_confirm", [1], "get"), ("delete", [1], "post"),
            ("shares", [1], "get"), ("shares", [1], "post"), ("revoke", [1, 1], "post"),
        ]:
            with self.subTest(name=name, method=method):
                response = getattr(self.recipient, method)(reverse(name, args=args))
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response["Location"].startswith(reverse("login") + "?"))

    def test_mutations_require_csrf_and_post(self):
        upload = self.upload()
        share, token = self.share(upload)
        secured = Client(enforce_csrf_checks=True)
        secured.force_login(self.owner)
        for name, args in [("delete", [upload.pk]), ("revoke", [upload.pk, share.pk]), ("logout", [])]:
            url = reverse(name, args=args)
            self.assertEqual(secured.get(url).status_code, 405)
            self.assertEqual(secured.post(url).status_code, 403)
        for name, args in [("shares", [upload.pk]), ("upload", [])]:
            self.assertEqual(secured.post(reverse(name, args=args)).status_code, 403)
        self.assertEqual(Client(enforce_csrf_checks=True).post(
            reverse("shared"), {"token": token},
        ).status_code, 403)

    @override_settings(MAX_UPLOAD_BYTES=8)
    def test_configurable_limit(self):
        response = self.client.post(reverse("upload"), {"file": SimpleUploadedFile("large.txt", b"x" * 9)})
        self.assertContains(response, "exceeds the upload limit")
        self.assertFalse(UploadedFile.objects.exists())
        self.assertFalse(EncryptedObject.objects.exists())
        self.assertFalse(Activity.objects.exists())
        self.upload("allowed.txt", b"x" * 8)

    @patch("files.views.log_activity", side_effect=DatabaseError)
    def test_failed_upload_rolls_back_file_and_ciphertext(self, log_activity):
        with self.assertLogs("files.security", level="WARNING"):
            response = self.client.post(reverse("upload"), {
                "file": SimpleUploadedFile(FILENAME, DATA),
            })
        self.assertContains(response, "The upload could not be saved")
        log_activity.assert_called_once()
        self.assertFalse(UploadedFile.objects.exists())
        self.assertFalse(EncryptedObject.objects.exists())

    def test_ciphertext_and_owner_download(self):
        upload = self.upload()
        second = self.upload()
        self.assertEqual(upload.original_name, FILENAME)
        self.assertEqual(upload.size, len(DATA))
        self.assertFalse(upload.file)
        self.assertNotIn(DATA, upload.encrypted.payload)
        self.assertNotEqual(upload.encrypted.payload[:12], second.encrypted.payload[:12])
        self.assertFalse(list(Path(self.storage.name).rglob("*")))
        response = self.client.get(reverse("download", args=[upload.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), DATA)
        self.assertEqual(response["Content-Disposition"], "attachment; filename*=utf-8''r%C3%A9sum%C3%A9.html")
        self.assertEqual(response["Content-Type"], "application/octet-stream")
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertEqual(response["Referrer-Policy"], "same-origin")
        self.assertEqual(self.recipient.get(f"/uploads/{FILENAME}").status_code, 404)
        dashboard = self.client.get(reverse("dashboard"))
        self.assertContains(dashboard, FILENAME)
        self.assertIn("script-src 'self'", dashboard["Content-Security-Policy"])
        self.assertIn("no-store", dashboard["Cache-Control"])

    def test_filename_is_escaped(self):
        self.upload("budget <draft>.txt")
        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, "budget &lt;draft&gt;.txt")
        self.assertNotContains(response, "budget <draft>.txt")

    def test_other_account_cannot_access_files_or_activity(self):
        upload = self.upload()
        share, _ = self.share(upload)
        self.recipient.force_login(self.other)
        for name, args, method in [
            ("download", [upload.pk], "get"), ("delete_confirm", [upload.pk], "get"),
            ("delete", [upload.pk], "post"), ("shares", [upload.pk], "get"),
            ("shares", [upload.pk], "post"), ("revoke", [upload.pk, share.pk], "post"),
        ]:
            with self.subTest(name=name, method=method), self.assertLogs("files.security", level="WARNING"):
                self.assertEqual(getattr(self.recipient, method)(reverse(name, args=args)).status_code, 404)
        self.assertNotContains(self.recipient.get(reverse("dashboard")), FILENAME)
        self.assertContains(self.recipient.get(reverse("activity")), "No file activity yet.")
        self.assertTrue(UploadedFile.objects.filter(pk=upload.pk).exists())
        self.assertIsNone(Share.objects.get(pk=share.pk).revoked_at)

    def test_public_download_and_generic_denials(self):
        upload = self.upload()
        share, token = self.share(upload)
        route = reverse("shared")
        self.assertContains(self.recipient.get(route), "Download shared file")
        valid = self.recipient.post(route, {"token": token})
        self.assertEqual(b"".join(valid.streaming_content), DATA)
        invalid = self.recipient.post(route, {"token": "Z" * 43})
        Share.objects.filter(pk=share.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        expired = self.recipient.post(route, {"token": token})
        Share.objects.filter(pk=share.pk).update(expires_at=timezone.now() + timedelta(minutes=1))
        self.client.post(reverse("revoke", args=[upload.pk, share.pk]))
        revoked = self.recipient.post(route, {"token": token})
        for response in (invalid, expired, revoked):
            self.assertContains(response, "This share link is unavailable.", status_code=404)
        self.assertEqual(invalid.context["denied"], revoked.context["denied"])
        self.assertEqual(Activity.objects.filter(kind=Activity.Kind.SHARED_DOWNLOAD).count(), 1)
        self.assertContains(self.client.get(reverse("shares", args=[upload.pk])), "Revoked")
        self.assertEqual(
            b"".join(self.client.get(reverse("download", args=[upload.pk])).streaming_content), DATA,
        )

    def test_one_time_share_denies_second_redemption(self):
        upload = self.upload()
        share, token = self.share(upload, one_time=True)
        route = reverse("shared")
        self.assertEqual(self.recipient.get(route).status_code, 200)
        share.refresh_from_db()
        self.assertIsNone(share.used_at)
        response = self.recipient.post(route, {"token": token})
        self.assertEqual(b"".join(response.streaming_content), DATA)
        share.refresh_from_db()
        self.assertIsNotNone(share.used_at)
        self.assertContains(self.client.get(reverse("shares", args=[upload.pk])), "Used")
        self.assertContains(
            Client().post(route, {"token": token}), "This share link is unavailable.", status_code=404,
        )
        self.assertEqual(Activity.objects.filter(kind=Activity.Kind.SHARED_DOWNLOAD).count(), 1)
        self.assertEqual(
            b"".join(self.client.get(reverse("download", args=[upload.pk])).streaming_content), DATA,
        )

    def test_reusable_share_allows_repeat_downloads(self):
        upload = self.upload()
        share, token = self.share(upload)
        for recipient in (self.recipient, Client()):
            response = recipient.post(reverse("shared"), {"token": token})
            self.assertEqual(b"".join(response.streaming_content), DATA)
        share.refresh_from_db()
        self.assertIsNone(share.used_at)
        self.assertEqual(Activity.objects.filter(kind=Activity.Kind.SHARED_DOWNLOAD).count(), 2)

    def test_one_time_share_cannot_serve_after_another_request_claims_it(self):
        upload = self.upload()
        share, token = self.share(upload, one_time=True)

        def decrypt_after_other_claim(obj):
            Share.objects.filter(pk=share.pk).update(used_at=timezone.now())
            return decrypt(obj)

        with patch("files.views.decrypt", side_effect=decrypt_after_other_claim):
            response = self.recipient.post(reverse("shared"), {"token": token})
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Activity.objects.filter(kind=Activity.Kind.SHARED_DOWNLOAD).exists())

    def test_expiration_validation(self):
        upload = self.upload()
        route = reverse("shares", args=[upload.pk])
        creation_key = self.client.get(route).context["form"]["creation_key"].value()
        for duration in [0, 1441, "invalid"]:
            response = self.client.post(route, {"duration": duration, "creation_key": creation_key})
            self.assertTrue(response.context["form"].has_error("duration"))
        self.assertFalse(Share.objects.exists())

        now = timezone.now()
        with patch("files.views.timezone.now", return_value=now):
            submitted = self.client.post(route, {"duration": 1440, "creation_key": creation_key})
        self.assertRedirects(submitted, route, status_code=303, fetch_redirect_response=False)
        self.assertContains(self.client.get(route), "Copy link")
        self.assertEqual(Share.objects.get().expires_at, now + timedelta(days=1))

    def test_share_creation_is_idempotent_and_refresh_safe(self):
        upload = self.upload()
        route = reverse("shares", args=[upload.pk])
        creation_key = self.client.get(route).context["form"]["creation_key"].value()
        other_tab = self.client.get(route).context["form"]["creation_key"].value()
        data = {"duration": 15, "creation_key": creation_key}
        for _ in range(2):
            self.assertRedirects(
                self.client.post(route, data), route, status_code=303, fetch_redirect_response=False,
            )
        self.assertContains(self.client.get(route), "Copy link")
        refreshed = self.client.get(route)
        self.assertNotContains(refreshed, "Copy link")
        self.assertRedirects(
            self.client.post(route, data), route, status_code=303, fetch_redirect_response=False,
        )
        self.assertNotContains(self.client.get(route), "Copy link")
        self.assertEqual(Share.objects.filter(upload=upload).count(), 1)
        self.assertEqual(Activity.objects.filter(kind=Activity.Kind.SHARE).count(), 1)

        self.assertNotEqual(other_tab, creation_key)
        self.assertNotContains(refreshed, "Create share link")
        self.assertRedirects(
            self.client.post(route, {"duration": 15, "creation_key": other_tab}),
            route, status_code=303, fetch_redirect_response=False,
        )
        self.assertEqual(Share.objects.filter(upload=upload).count(), 1)

    def test_can_create_new_link_after_revocation_expiration_or_use(self):
        for end in ("revoke", "expire", "use"):
            with self.subTest(end=end):
                upload = self.upload()
                share, token = self.share(upload, one_time=(end == "use"))
                if end == "revoke":
                    self.client.post(reverse("revoke", args=[upload.pk, share.pk]))
                elif end == "expire":
                    Share.objects.filter(pk=share.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
                else:
                    self.recipient.post(reverse("shared"), {"token": token}).close()
                replacement, _ = self.share(upload)
                self.assertNotEqual(replacement.pk, share.pk)
                self.assertEqual(upload.shares.active(timezone.now()).count(), 1)

    def test_active_links_from_before_upgrade_also_block_creation(self):
        upload = self.upload()
        share, _ = self.share(upload)
        Share.objects.filter(pk=share.pk).update(occupies_active_slot=False)
        route = reverse("shares", args=[upload.pk])
        form_page = self.client.get(route)
        self.assertContains(form_page, "already has an active link")
        response = self.client.post(route, {
            "duration": 15, "creation_key": form_page.context["form"]["creation_key"].value(),
        })
        self.assertRedirects(response, route, status_code=303, fetch_redirect_response=False)
        self.assertEqual(upload.shares.count(), 1)

    def test_profile_picture_upload_replace_and_remove(self):
        account = reverse("account")
        photo = reverse("profile_picture")
        self.assertContains(self.client.get(account), self.owner.email)
        self.assertEqual(self.client.get(photo).status_code, 404)
        for color in ("red", "blue"):
            source = BytesIO()
            metadata = PngImagePlugin.PngInfo()
            metadata.add_text("Comment", "synthetic private metadata")
            Image.new("RGB", (300, 180), color).save(source, format="PNG", pnginfo=metadata)
            self.assertRedirects(self.client.post(account, {
                "photo": SimpleUploadedFile("profile.png", source.getvalue(), content_type="image/png"),
            }), account)
            avatar = self.client.get(photo)
            self.assertEqual(avatar["Content-Type"], "image/png")
            self.assertEqual(avatar["Cross-Origin-Resource-Policy"], "same-origin")
            self.assertIn("no-store", avatar["Cache-Control"])
            with Image.open(BytesIO(avatar.content)) as processed:
                self.assertEqual(processed.size, (256, 256))
                self.assertEqual(processed.getpixel((0, 0)), Image.new("RGBA", (1, 1), color).getpixel((0, 0)))
                self.assertNotIn("Comment", processed.info)
            self.assertNotIn(avatar.content, ProfilePicture.objects.get(user=self.owner).payload)
            self.assertContains(self.client.get(reverse("dashboard")), f'src="{photo}"')
        self.assertEqual(ProfilePicture.objects.count(), 1)

        self.recipient.force_login(self.other)
        self.assertEqual(self.recipient.get(photo).status_code, 404)
        self.recipient.post(reverse("remove_profile_picture"))
        self.assertTrue(ProfilePicture.objects.filter(user=self.owner).exists())
        self.assertRedirects(self.client.post(reverse("remove_profile_picture")), account)
        self.assertEqual(self.client.get(photo).status_code, 404)

    def test_profile_picture_uses_validated_crop_coordinates(self):
        account = reverse("account")
        image = Image.new("RGB", (400, 200), "red")
        image.paste("blue", (200, 0, 400, 200))
        source = BytesIO()
        image.save(source, format="PNG")

        def upload_crop(**crop):
            return self.client.post(account, {
                **crop, "photo": SimpleUploadedFile("crop.png", source.getvalue(), content_type="image/png"),
            })

        response = upload_crop(crop_x=100, crop_y=50, crop_zoom=200)
        self.assertRedirects(response, account)
        saved = self.client.get(reverse("profile_picture")).content
        with Image.open(BytesIO(saved)) as normalized:
            self.assertEqual(normalized.getpixel((0, 0)), (0, 0, 255, 255))
        response = upload_crop(crop_x=101, crop_y=50, crop_zoom=200)
        self.assertTrue(response.context["form"].has_error("crop_x"))
        self.assertEqual(self.client.get(reverse("profile_picture")).content, saved)

    def test_recrop_uses_the_saved_source_and_rejects_stale_selection(self):
        account = reverse("account")
        avatar = reverse("profile_picture")
        source_url = reverse("profile_picture_source")
        original = Image.new("RGB", (400, 200), "red")
        original.paste("blue", (200, 0, 400, 200))
        source = BytesIO()
        original.save(source, format="PNG")

        def upload():
            return self.client.post(account, {
                "photo": SimpleUploadedFile("crop.png", source.getvalue(), content_type="image/png"),
                "crop_x": 100, "crop_y": 50, "crop_zoom": 200,
            })

        self.assertRedirects(upload(), account)
        picture = ProfilePicture.objects.get(user=self.owner)
        initial_source = self.client.get(source_url)
        with Image.open(BytesIO(initial_source.content)) as full_photo:
            self.assertEqual(full_photo.size, (400, 200))
        self.assertNotIn(initial_source.content, picture.source_payload)
        self.assertIn("no-store", initial_source["Cache-Control"])
        self.assertEqual(self.recipient.get(source_url).status_code, 302)
        self.recipient.force_login(self.other)
        self.assertEqual(self.recipient.get(source_url).status_code, 404)

        recrop = {"saved_source": str(picture.source_revision), "crop_x": 0, "crop_y": 50, "crop_zoom": 200}
        self.assertRedirects(self.client.post(account, recrop), account)
        with Image.open(BytesIO(self.client.get(avatar).content)) as cropped:
            self.assertEqual(cropped.getpixel((0, 0)), (255, 0, 0, 255))
        picture.refresh_from_db()
        self.assertEqual(picture.crop_settings["crop_x"], 0)
        self.assertEqual(self.client.get(source_url).content, initial_source.content)

        self.assertRedirects(upload(), account)
        response = self.client.post(account, recrop)
        self.assertContains(response, "The saved photo could not be cropped.")
        with Image.open(BytesIO(self.client.get(avatar).content)) as cropped:
            self.assertEqual(cropped.getpixel((0, 0)), (0, 0, 255, 255))

    def test_existing_profile_picture_can_be_recropped_from_its_saved_avatar(self):
        account = reverse("account")
        source = BytesIO()
        Image.new("RGB", (256, 256), "red").save(source, format="PNG")
        self.assertRedirects(self.client.post(account, {
            "photo": SimpleUploadedFile("legacy.png", source.getvalue(), content_type="image/png"),
        }), account)
        picture = ProfilePicture.objects.get(user=self.owner)
        ProfilePicture.objects.filter(pk=picture.pk).update(source_payload=b"")
        original_avatar = self.client.get(reverse("profile_picture")).content
        self.assertEqual(self.client.get(reverse("profile_picture_source")).content, original_avatar)
        self.assertRedirects(self.client.post(account, {
            "saved_source": str(picture.source_revision), "crop_zoom": 150,
        }), account)
        picture.refresh_from_db()
        self.assertTrue(picture.source_payload)
        self.assertEqual(self.client.get(reverse("profile_picture_source")).content, original_avatar)

    def test_profile_picture_validation_and_request_guards(self):
        account = reverse("account")
        photo = reverse("profile_picture")
        remove = reverse("remove_profile_picture")
        for route in (account, photo, remove):
            with self.subTest(route=route):
                self.assertEqual(self.recipient.get(route).status_code, 302)
                self.assertEqual(self.recipient.post(route).status_code, 302)
        self.assertEqual(self.client.get(remove).status_code, 405)
        secure_client = Client(enforce_csrf_checks=True)
        secure_client.force_login(self.owner)
        self.assertEqual(secure_client.post(account).status_code, 403)
        self.assertEqual(secure_client.post(remove).status_code, 403)
        rejected = [
            (b"not a raster image", "Upload a valid JPEG, PNG, or WebP image."),
            (b"x" * (2 * 1024 * 1024 + 1), "Choose an image that is 2 MB or smaller."),
        ]
        wide = BytesIO()
        Image.new("RGB", (4097, 1)).save(wide, format="PNG")
        rejected.append((wide.getvalue(), "Choose an image up to 4,096 pixels per side."))
        for data, error in rejected:
            with self.subTest(error=error):
                response = self.client.post(account, {
                    "photo": SimpleUploadedFile("image.png", data, content_type="image/png"),
                })
                self.assertContains(response, error)
        self.assertFalse(ProfilePicture.objects.exists())

    def test_delete_account_requires_password_and_removes_owner_data(self):
        upload = self.upload()
        share, token = self.share(upload)
        ProfilePicture.objects.create(user=self.owner, payload=b"synthetic")
        other_upload = UploadedFile.objects.create(owner=self.other, original_name="other.txt")
        Activity.objects.create(owner=self.other, filename="other.txt", kind=Activity.Kind.UPLOAD)
        second_owner_session = Client()
        second_owner_session.force_login(self.owner)
        owner_id = self.owner.pk
        route = reverse("delete_account")

        self.assertContains(self.client.get(route), "Delete account?")
        secured = Client(enforce_csrf_checks=True)
        secured.force_login(self.owner)
        self.assertEqual(secured.post(route, {"password": PASSWORD}).status_code, 403)
        self.assertContains(self.client.post(route, {"password": "incorrect"}), "Incorrect password.")
        self.assertTrue(self.users.objects.filter(pk=owner_id).exists())
        self.assertTrue(Share.objects.filter(pk=share.pk).exists())

        self.assertRedirects(self.client.post(route, {"password": PASSWORD}), reverse("login"))
        self.assertFalse(self.users.objects.filter(pk=owner_id).exists())
        self.assertFalse(LoginEmail.objects.filter(user_id=owner_id).exists())
        self.assertFalse(ProfilePicture.objects.filter(user_id=owner_id).exists())
        self.assertFalse(UploadedFile.objects.filter(pk=upload.pk).exists())
        self.assertFalse(EncryptedObject.objects.filter(upload_id=upload.pk).exists())
        self.assertFalse(Share.objects.filter(pk=share.pk).exists())
        self.assertFalse(Activity.objects.filter(owner_id=owner_id).exists())
        self.assertTrue(UploadedFile.objects.filter(pk=other_upload.pk).exists())
        self.assertTrue(Activity.objects.filter(owner=self.other).exists())
        self.assertRedirects(second_owner_session.get(reverse("account")), "/login/?next=/account/")
        self.assertEqual(self.recipient.post(reverse("shared"), {"token": token}).status_code, 404)

    def test_delete_account_requires_legacy_upload_conversion(self):
        upload = UploadedFile.objects.create(owner=self.owner, file="uploads/legacy.txt")
        response = self.client.post(reverse("delete_account"), {"password": PASSWORD})
        self.assertContains(response, "still has legacy uploads")
        self.assertTrue(self.users.objects.filter(pk=self.owner.pk).exists())
        self.assertTrue(UploadedFile.objects.filter(pk=upload.pk).exists())

    def test_clear_activity_requires_confirmation_and_affects_only_the_owner(self):
        upload = self.upload()
        share, _ = self.share(upload)
        Activity.objects.create(owner=self.other, filename="other.txt", kind=Activity.Kind.UPLOAD)
        route = reverse("clear_activity")
        self.assertContains(self.client.get(route), "Clear activity?")
        self.assertEqual(Activity.objects.filter(owner=self.owner).count(), 2)
        secured = Client(enforce_csrf_checks=True)
        secured.force_login(self.owner)
        self.assertEqual(secured.post(route).status_code, 403)
        self.assertRedirects(self.client.post(route), reverse("activity"))
        self.assertFalse(Activity.objects.filter(owner=self.owner).exists())
        self.assertTrue(Activity.objects.filter(owner=self.other).exists())
        self.assertTrue(UploadedFile.objects.filter(pk=upload.pk).exists())
        self.assertTrue(Share.objects.filter(pk=share.pk, revoked_at__isnull=True).exists())

    def test_share_links_sidebar_lists_only_the_owners_shares(self):
        upload = self.upload()
        _, token = self.share(upload, one_time=True)
        route = reverse("share_links")
        response = self.client.get(route)
        self.assertContains(response, FILENAME)
        self.assertContains(response, "One-time")
        self.assertContains(response, reverse("shares", args=[upload.pk]))
        self.assertNotContains(response, token)

        self.recipient.force_login(self.other)
        response = self.recipient.get(route)
        self.assertContains(response, "No share links yet.")
        self.assertNotContains(response, FILENAME)

    def test_owner_deletion_and_activity(self):
        upload = self.upload()
        share, token = self.share(upload)
        self.client.get(reverse("download", args=[upload.pk])).close()
        self.recipient.post(reverse("shared"), {"token": token}).close()
        self.client.post(reverse("revoke", args=[upload.pk, share.pk]))
        self.client.post(reverse("revoke", args=[upload.pk, share.pk]))
        response = self.client.post(reverse("delete", args=[upload.pk]))
        self.assertRedirects(response, reverse("dashboard"))
        self.assertFalse(UploadedFile.objects.exists())
        self.assertFalse(EncryptedObject.objects.exists())
        self.assertFalse(Share.objects.exists())
        activity = self.client.get(reverse("activity"))
        for kind in Activity.Kind:
            self.assertContains(activity, kind.label)
            self.assertEqual(Activity.objects.filter(owner=self.owner, kind=kind).count(), 1)
        self.assertNotContains(activity, token)
        self.assertEqual(self.recipient.post(reverse("shared"), {"token": token}).status_code, 404)

    def test_corrupt_and_missing_ciphertext(self):
        upload = self.upload()
        share, token = self.share(upload, one_time=True)
        EncryptedObject.objects.filter(upload=upload).update(payload=b"x" * 40)
        self.assertEqual(self.client.get(reverse("download", args=[upload.pk])).status_code, 404)
        self.assertEqual(self.recipient.post(reverse("shared"), {"token": token}).status_code, 404)
        EncryptedObject.objects.filter(upload=upload).delete()
        self.assertEqual(self.client.get(reverse("download", args=[upload.pk])).status_code, 404)
        self.assertFalse(Activity.objects.filter(kind__in=[
            Activity.Kind.DOWNLOAD, Activity.Kind.SHARED_DOWNLOAD,
        ]).exists())
        share.refresh_from_db()
        self.assertIsNone(share.used_at)

    @override_settings(LOGIN_ATTEMPTS_PER_MINUTE=2, SHARE_ATTEMPTS_PER_MINUTE=1)
    @patch("files.security.time.time", return_value=1_800_000_000)
    def test_rate_limits_and_generic_login_failures(self, clock):
        with self.assertLogs("files.security", level="WARNING") as logs:
            for email in ("unknown@example.test", self.owner.email):
                self.assertContains(self.recipient.post(reverse("login"), {
                    "email": email, "password": "wrong synthetic password",
                }), "Invalid email or password.", status_code=400)
            response = self.recipient.post(reverse("login"), {"email": self.owner.email, "password": PASSWORD})
            self.assertEqual(response.status_code, 429)
            self.assertEqual(self.recipient.post(reverse("shared"), {"token": "invalid"}).status_code, 404)
            self.assertEqual(self.recipient.post(reverse("shared"), {"token": "invalid"}).status_code, 429)
        self.assertNotIn(self.owner.email, str(logs.output))
        clock.return_value += 60
        self.assertRedirects(self.recipient.post(reverse("login"), {
            "email": self.owner.email, "password": PASSWORD,
        }), reverse("dashboard"))

    def test_legacy_conversion_retries_and_preserves_ownership(self):
        upload = UploadedFile.objects.create(owner=self.owner, file="uploads/legacy.txt")
        path = Path(self.storage.name, upload.file.name)
        output = StringIO()
        with self.assertRaises(CommandError):
            call_command("convert_legacy_uploads", stdout=output, stderr=output)
        upload.refresh_from_db()
        self.assertEqual(upload.file.name, "uploads/legacy.txt")
        path.parent.mkdir()
        path.write_bytes(DATA)
        call_command("convert_legacy_uploads", stdout=output)
        call_command("convert_legacy_uploads", stdout=output)
        upload.refresh_from_db()
        self.assertEqual(upload.owner, self.owner)
        self.assertEqual(upload.display_name, "legacy.txt")
        self.assertEqual(path.read_bytes(), DATA)
        self.assertEqual(EncryptedObject.objects.count(), 1)
        self.assertEqual(
            b"".join(self.client.get(reverse("download", args=[upload.pk])).streaming_content), DATA,
        )

    def test_operator_can_restore_legacy_login(self):
        call_command("set_login_email", self.owner.username, "updated@example.test", stdout=StringIO())
        self.assertRedirects(self.recipient.post(reverse("login"), {
            "email": "updated@example.test", "password": PASSWORD,
        }), reverse("dashboard"))
        self.assertEqual(LoginEmail.objects.get(user=self.owner).email, "updated@example.test")
        with self.assertRaises(CommandError):
            call_command("set_login_email", self.other.username, "UPDATED@example.test", stdout=StringIO())


class LegacyMigrationTests(TransactionTestCase):
    def test_migration_keeps_original_users_and_files(self):
        old = [("files", "0001_initial")]
        executor = MigrationExecutor(connection)
        new = executor.loader.graph.leaf_nodes()
        executor.migrate(old)
        try:
            old_apps = executor.loader.project_state(old).apps
            users = old_apps.get_model("auth", "User").objects
            unique = users.create(username="unique", email="Unique@Example.test")
            users.create(username="no-mail")
            users.create(username="duplicate-one", email="duplicate@example.test")
            users.create(username="duplicate-two", email="DUPLICATE@example.test")
            legacy = old_apps.get_model("files", "UploadedFile").objects.create(
                owner_id=unique.pk, file="uploads/legacy.txt",
            )
            MigrationExecutor(connection).migrate(new)
            self.assertEqual(LoginEmail.objects.get().user_id, unique.pk)
            self.assertEqual(LoginEmail.objects.get().email, "unique@example.test")
            self.assertEqual(get_user_model().objects.count(), 4)
            upload = UploadedFile.objects.get(pk=legacy.pk)
            self.assertEqual(upload.owner_id, unique.pk)
            self.assertEqual(upload.file.name, "uploads/legacy.txt")
            self.assertFalse(EncryptedObject.objects.exists())
        finally:
            MigrationExecutor(connection).migrate(new)
