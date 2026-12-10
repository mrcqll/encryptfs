import base64
import hashlib
import logging
import secrets
import time

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.core.files.uploadhandler import MemoryFileUploadHandler, StopUpload
from django.db.models import F
from django.utils.cache import add_never_cache_headers
from django.utils.crypto import salted_hmac

from .models import EncryptedObject, RequestWindow

logger = logging.getLogger(__name__)

TOKEN_LENGTH = 43  # Unpadded URL-safe base64 encoding of 32 bytes.


def share_token(upload_id, creation_key):
    # A random creation key identifies the submission. Only the server can derive its bearer token.
    mac = salted_hmac("encryptfs.share", f"{upload_id}:{creation_key}", algorithm="sha256")
    return base64.urlsafe_b64encode(mac.digest()).rstrip(b"=").decode("ascii")


def token_digest(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def record_request(request, endpoint, limit):
    minute = int(time.time()) // 60
    address = request.META.get("REMOTE_ADDR", "unknown")
    client = salted_hmac(f"encryptfs.rate.{endpoint}", address, algorithm="sha256").hexdigest()
    window, _ = RequestWindow.objects.get_or_create(client=client, minute=minute)
    updated = RequestWindow.objects.filter(pk=window.pk, count__lt=limit).update(count=F("count") + 1)
    if updated and window.count == 0:
        RequestWindow.objects.filter(minute__lt=minute - 2).delete()
    return bool(updated)


class ResponseHeaders:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
            "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
        )
        if not request.path.startswith(settings.STATIC_URL):
            add_never_cache_headers(response)
        return response


class BoundedUploadHandler(MemoryFileUploadHandler):
    """Keep accepted uploads in memory and stop buffering at the configured limit."""

    def handle_raw_input(self, input_data, META, content_length, boundary, encoding=None):
        self.activated = True

    def receive_data_chunk(self, raw_data, start):
        if start + len(raw_data) > settings.MAX_UPLOAD_BYTES:
            self.request.upload_too_large = True
            raise StopUpload()
        return super().receive_data_chunk(raw_data, start)


def associated_data(obj):
    return f"encryptfs:v1:{obj.id}:{obj.upload_id}".encode("ascii")


def seal(plaintext, context):
    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(settings.FILE_ENCRYPTION_KEY).encrypt(nonce, plaintext, context)


def unseal(payload, context):
    return AESGCM(settings.FILE_ENCRYPTION_KEY).decrypt(payload[:12], payload[12:], context)


def save_encrypted(upload, plaintext):
    obj = EncryptedObject(upload=upload)
    obj.payload = seal(plaintext, associated_data(obj))
    obj.save(force_insert=True)


def decrypt(obj):
    return unseal(obj.payload, associated_data(obj))
