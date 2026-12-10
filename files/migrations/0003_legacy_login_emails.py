from collections import Counter

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import migrations


def reuse_unique_emails(apps, schema_editor):
    users = apps.get_model("auth", "User").objects.using(schema_editor.connection.alias)
    identities = apps.get_model("files", "LoginEmail").objects.using(schema_editor.connection.alias)
    candidates = []
    for pk, email in users.exclude(email="").values_list("pk", "email").iterator():
        email = email.strip().lower()
        try:
            validate_email(email)
        except ValidationError:
            continue
        if len(email) <= 254:
            candidates.append((pk, email))
    counts = Counter(email for _, email in candidates)
    for user_id, email in candidates:
        if counts[email] == 1:
            identities.get_or_create(email=email, defaults={"user_id": user_id})


class Migration(migrations.Migration):
    dependencies = [("files", "0002_uploadedfile_original_name_uploadedfile_size_and_more")]
    operations = [migrations.RunPython(reuse_unique_emails, migrations.RunPython.noop)]
