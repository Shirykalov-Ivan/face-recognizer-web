import os
from getpass import getpass

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Создать учётную запись без автоматического доступа к архивам"

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--admin", action="store_true")
        parser.add_argument("--if-no-admin", action="store_true")

    def handle(self, username, admin, if_no_admin, **kwargs):
        if if_no_admin:
            if not admin:
                raise CommandError("Параметр --if-no-admin требует --admin")
            if get_user_model().objects.filter(is_superuser=True).exists():
                self.stdout.write("Администратор уже создан. Пароль сохранился.")
                return
        account = get_user_model()(
            username=username, is_superuser=admin, is_staff=admin
        )
        password = os.environ.get("ACCOUNT_PASSWORD") or getpass("Пароль: ")
        if "ACCOUNT_PASSWORD" not in os.environ and password != getpass(
            "Повторите пароль: "
        ):
            raise CommandError("Пароли не совпадают")
        try:
            validate_password(password, account)
            account.set_password(password)
            account.full_clean()
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from exc
        account.save()
        self.stdout.write("Учётная запись создана")
