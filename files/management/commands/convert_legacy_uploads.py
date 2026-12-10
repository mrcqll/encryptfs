from pathlib import Path, PurePosixPath

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from files.models import UploadedFile
from files.security import save_encrypted


class Command(BaseCommand):
    help = "Encrypt prototype uploads in the database while preserving the original files on disk."

    def handle(self, **options):
        root = Path(settings.MEDIA_ROOT).resolve() / "uploads"
        failures = 0
        candidates = UploadedFile.objects.exclude(file="").values_list("pk", flat=True)
        for pk in list(candidates):
            try:
                with transaction.atomic():
                    upload = UploadedFile.objects.select_for_update().filter(pk=pk).exclude(file="").first()
                    if upload is None:
                        continue
                    relative = PurePosixPath(upload.file.name)
                    source = (root.parent / relative).resolve()
                    if relative.parts[:1] != ("uploads",) or not source.is_relative_to(root):
                        raise ValueError("unsafe legacy path")
                    with source.open("rb") as handle:
                        plaintext = handle.read(settings.MAX_UPLOAD_BYTES + 1)
                    if len(plaintext) > settings.MAX_UPLOAD_BYTES:
                        raise ValueError("file exceeds conversion limit")
                    save_encrypted(upload, plaintext)
                    upload.original_name = relative.name
                    upload.size = len(plaintext)
                    upload.file = ""
                    upload.save(update_fields=["file", "original_name", "size"])
                self.stdout.write(f"Converted file {pk}.")
            except (OSError, ValueError):
                failures += 1
                self.stderr.write(f"File {pk} was left unchanged. Check the path, size, and permissions.")
        if failures:
            raise CommandError(f"{failures} legacy uploads require attention.")
