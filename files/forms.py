from django import forms
from django.conf import settings
from django.contrib.auth import get_user_model, password_validation
from django.core.validators import validate_email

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
