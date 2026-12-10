import uuid
from pathlib import PurePosixPath

from django.conf import settings
from django.db import models
from django.utils import timezone


class LoginEmail(models.Model):
    email = models.EmailField(primary_key=True)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)


class ProfilePicture(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, primary_key=True, on_delete=models.CASCADE)
    payload = models.BinaryField(editable=False)
    source_payload = models.BinaryField(default=b"", editable=False)
    source_revision = models.UUIDField(default=uuid.uuid4, editable=False)
    crop_settings = models.JSONField(default=dict, editable=False)


class UploadedFile(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    file = models.FileField(upload_to="uploads/", blank=True)  # Legacy plaintext pointer
    original_name = models.CharField(max_length=255, blank=True)
    size = models.PositiveBigIntegerField(null=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)

    @property
    def display_name(self):
        return self.original_name or PurePosixPath(self.file.name).name

    def __str__(self):
        return self.display_name


class EncryptedObject(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    upload = models.OneToOneField(UploadedFile, on_delete=models.CASCADE, related_name="encrypted")
    payload = models.BinaryField(editable=False)


class ShareQuerySet(models.QuerySet):
    def active(self, at):
        return self.filter(revoked_at__isnull=True, used_at__isnull=True, expires_at__gt=at)


class Share(models.Model):
    objects = ShareQuerySet.as_manager()

    upload = models.ForeignKey(UploadedFile, on_delete=models.CASCADE, related_name="shares")
    token_digest = models.CharField(max_length=64, unique=True, editable=False)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True)
    one_time = models.BooleanField(default=False)
    used_at = models.DateTimeField(null=True)
    creation_key = models.UUIDField(null=True, editable=False)
    occupies_active_slot = models.BooleanField(default=False, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["upload", "creation_key"], name="unique_share_creation"),
            models.UniqueConstraint(
                fields=["upload"], condition=models.Q(occupies_active_slot=True),
                name="unique_active_share_per_upload",
            ),
        ]

    @property
    def status(self):
        if self.revoked_at:
            return "Revoked"
        if self.used_at:
            return "Used"
        if self.expires_at <= timezone.now():
            return "Expired"
        return "Active"


class Activity(models.Model):
    class Kind(models.TextChoices):
        UPLOAD = "upload", "Uploaded"
        DOWNLOAD = "download", "Owner download"
        SHARE = "share", "Share created"
        SHARED_DOWNLOAD = "shared_download", "Shared download"
        REVOKE = "revoke", "Share revoked"
        DELETE = "delete", "Deleted"

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    filename = models.CharField(max_length=255)
    kind = models.CharField(max_length=20, choices=Kind)
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["owner", "-timestamp"])]


class RequestWindow(models.Model):
    client = models.CharField(max_length=64)
    minute = models.PositiveBigIntegerField(db_index=True)
    count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["client", "minute"], name="unique_request_window"),
        ]
