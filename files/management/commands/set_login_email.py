from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from files.forms import normalize_email
from files.models import LoginEmail


class Command(BaseCommand):
    help = "Assign a verified email to an existing account without changing its ID or password."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("email")

    def handle(self, *args, **options):
        users = get_user_model().objects
        try:
            email = normalize_email(options["email"])
            if len(email) > 254:
                raise ValidationError("Email too long")
        except ValidationError:
            raise CommandError("Supply a valid email address.") from None

        try:
            with transaction.atomic():
                user = users.select_for_update().get(username=options["username"])
                if users.filter(email__iexact=email).exclude(pk=user.pk).exists():
                    raise CommandError("That email is already assigned to another account.")
                LoginEmail.objects.filter(user=user).exclude(pk=email).delete()
                LoginEmail.objects.get_or_create(user=user, email=email)
                user.email = email
                user.save(update_fields=["email"])
        except get_user_model().DoesNotExist:
            raise CommandError("The existing username was not found.") from None
        except IntegrityError:
            raise CommandError("That email is already assigned to another account.") from None
        self.stdout.write("Login email assigned.")
