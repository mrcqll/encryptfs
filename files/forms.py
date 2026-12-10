from io import BytesIO

from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model, password_validation
from django.core.validators import validate_email
from PIL import Image, ImageOps

from .models import LoginEmail


def normalize_email(value):
    email = value.strip().lower()
    validate_email(email)
    return email


class SignInForm(forms.Form):
    email = forms.EmailField(max_length=254)
    password = forms.CharField(strip=False, max_length=4096, widget=forms.PasswordInput)

    def clean_email(self):
        return normalize_email(self.cleaned_data["email"])


class RegistrationForm(SignInForm):
    password = forms.CharField(
        strip=False, max_length=4096, widget=forms.PasswordInput,
        help_text=password_validation.password_validators_help_text_html(),
    )
    confirm_password = forms.CharField(strip=False, max_length=4096, widget=forms.PasswordInput)

    def clean_email(self):
        email = super().clean_email()
        if (LoginEmail.objects.filter(pk=email).exists()
                or get_user_model().objects.filter(email__iexact=email).exists()):
            raise forms.ValidationError("This email address is already registered.")
        return email

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get("password")
        if password and cleaned.get("confirm_password") != password:
            self.add_error("confirm_password", "Passwords must match.")
        if password:
            try:
                password_validation.validate_password(
                    password, get_user_model()(email=cleaned.get("email", ""))
                )
            except forms.ValidationError as error:
                self.add_error("password", error)
        return cleaned


class FileUploadForm(forms.Form):
    file = forms.FileField()

    def clean_file(self):
        upload = self.cleaned_data["file"]
        if upload.size > settings.MAX_UPLOAD_BYTES:
            raise forms.ValidationError("The file exceeds the upload limit.")
        return upload


class ShareForm(forms.Form):
    creation_key = forms.UUIDField(widget=forms.HiddenInput)
    duration = forms.IntegerField(
        label="Expires in (minutes)", min_value=1, max_value=1440, initial=60,
        help_text="Choose 1–1,440 minutes (up to 24 hours).",
    )
    one_time = forms.BooleanField(
        label="One-time use", required=False,
        help_text="Allow one download. Leave unchecked to allow repeat downloads until expiration.",
    )


class ProfilePictureForm(forms.Form):
    photo = forms.FileField(
        label="Choose a photo",
        widget=forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp"}),
    )

    crop_x = forms.IntegerField(
        label="Horizontal position", min_value=0, max_value=100, initial=50,
        required=False, widget=forms.NumberInput(attrs={"type": "range"}),
    )
    crop_y = forms.IntegerField(
        label="Vertical position", min_value=0, max_value=100, initial=50,
        required=False, widget=forms.NumberInput(attrs={"type": "range"}),
    )
    crop_zoom = forms.IntegerField(
        label="Zoom", min_value=100, max_value=300, initial=100,
        required=False, widget=forms.NumberInput(attrs={"type": "range"}),
    )

    def clean(self):
        cleaned = super().clean()
        if self.errors:
            return cleaned
        x, y, zoom = (
            self.fields[name].initial if cleaned[name] is None else cleaned[name]
            for name in ("crop_x", "crop_y", "crop_zoom")
        )
        try:
            cleaned["photo"] = self.normalize_photo(cleaned["photo"], x, y, zoom)
        except forms.ValidationError as error:
            self.add_error("photo", error)
        return cleaned

    @staticmethod
    def normalize_photo(photo, x, y, zoom):
        if photo.size > 2 * 1024 * 1024:
            raise forms.ValidationError("Choose an image that is 2 MB or smaller.")
        try:
            with Image.open(photo, formats=("JPEG", "PNG", "WEBP")) as image:
                if max(image.size) > 4096:
                    raise forms.ValidationError("Choose an image up to 4,096 pixels per side.")
                if getattr(image, "is_animated", False):
                    raise forms.ValidationError("Choose a still image.")
                oriented = ImageOps.exif_transpose(image).convert("RGBA")
                side = min(oriented.size) * 100 / zoom
                left = (oriented.width - side) * x / 100
                top = (oriented.height - side) * y / 100
                cropped = oriented.resize(
                    (256, 256), Image.Resampling.LANCZOS, box=(left, top, left + side, top + side),
                )
                # Rebuild from pixels to discard metadata and any embedded profile.
                normalized = Image.frombytes("RGBA", cropped.size, cropped.tobytes())
                output = BytesIO()
                normalized.save(output, format="PNG")
                return output.getvalue()
        except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
            raise forms.ValidationError("Upload a valid JPEG, PNG, or WebP image.") from error


class DeleteAccountForm(forms.Form):
    password = forms.CharField(
        label="Current password", strip=False, max_length=4096,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )
