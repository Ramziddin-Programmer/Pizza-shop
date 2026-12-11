"""
Super Admin yaratish — alohida boshqaruv login-paroli bilan:

    python manage.py create_superadmin --username boss --email boss@pizzashop.uz

Parol tizim tomonidan generatsiya qilinadi va FAQAT SHU YERDA BIR MARTA ko'rsatiladi (bazada faqat Argon2 xeshi).
Birinchi kirishda yangi shaxsiy parol o'rnatish majburiy (must_change_password).
Hisob bor bo'lsa — paroli tiklanadi (yana bir martalik parol).
"""
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.core.exceptions import ValidationError

from apps.accounts.models import User
from apps.accounts.passwords import issue_temporary_password
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.core.db import atomic_all


class Command(BaseCommand):
    help = "Super Admin hisobini yaratadi (1 martalik vaqtinchalik parol bilan)."

    def add_arguments(self, parser):
        parser.add_argument("--username", default="superadmin")
        parser.add_argument("--email", default="")
        parser.add_argument("--first-name", default="Super")
        parser.add_argument("--last-name", default="Admin")

    def handle(self, *args, username, email, first_name, last_name, **opts):
        if email:
            try:
                validate_email(email)
            except ValidationError:
                raise CommandError("Email noto'g'ri.") from None
        with atomic_all():
            user = User.objects.filter(username__iexact=username).first()
            created = user is None
            if created:
                if email and User.objects.filter(email__iexact=email).exists():
                    raise CommandError("Bu email boshqa hisobda band.")
                user = User(username=username, email=email or None, first_name=first_name, last_name=last_name)
            elif user.role != User.Role.SUPER_ADMIN:
                raise CommandError(f"“{username}” — {user.get_role_display()} hisobi. Boshqa login tanlang.")
            user.role = User.Role.SUPER_ADMIN
            user.is_active = True
            password = issue_temporary_password(user)  # save() ham shu yerda
            log_action(
                AuditLog.Action.CREATE if created else AuditLog.Action.PASSWORD_RESET, user,
                actor=None, note="manage.py create_superadmin",
            )
        self.stdout.write(self.style.WARNING(
            "\n  Bu parol FAQAT HOZIR ko'rsatiladi — hech qayerda saqlanmaydi. Birinchi kirishda yangisini o'rnatasiz.\n"
        ))
        self.stdout.write(f"  Login:  {user.username}\n  Parol:  {password}\n")
        self.stdout.write(self.style.SUCCESS(
            f"Super Admin {'yaratildi' if created else 'paroli tiklandi'}. Kirish: /staff/login/"
        ))
