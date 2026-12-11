"""
2-bosqich: rollar (RBAC) va universal login.

- username qaytariladi (USERNAME_FIELD), mavjud foydalanuvchilar uchun avtomatik to'ldiriladi;
- email va telefon ixtiyoriy, lekin to'ldirilgan bo'lsa takrorlanmaydi (unique + NULL);
- role: customer / courier / manager / super_admin.
"""
import re

import django.core.validators
from django.db import migrations, models


def fill_usernames(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    taken = set()
    for user in User.objects.order_by("pk"):
        user.email = (user.email or "").strip().lower() or None
        if user.email:
            base = user.email.split("@")[0]
        elif user.phone:
            base = "u" + user.phone[-9:]
        else:
            base = "user"
        base = re.sub(r"[^a-z0-9_.]", "", base.lower())[:24] or "user"
        candidate, n = base, 1
        while candidate in taken:
            n += 1
            candidate = f"{base}{n}"
        taken.add(candidate)
        user.username = candidate
        if user.is_superuser:
            user.role = "super_admin"
        user.is_staff = user.is_superuser = user.role == "super_admin"
        user.save(update_fields=["username", "email", "role", "is_staff", "is_superuser"])


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0002_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="username",
            field=models.CharField(max_length=32, null=True, verbose_name="Username"),
        ),
        migrations.AddField(
            model_name="user",
            name="role",
            field=models.CharField(
                choices=[("customer", "Customer"), ("courier", "Courier"), ("manager", "Manager"), ("super_admin", "Super Admin")],
                db_index=True, default="customer", max_length=20, verbose_name="Rol",
            ),
        ),
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.EmailField(blank=True, max_length=254, null=True, verbose_name="Email"),
        ),
        migrations.AlterField(
            model_name="user",
            name="phone",
            field=models.CharField(
                blank=True, help_text="Buyurtma berishda majburiy. Google/Apple orqali kirganlarda bo'sh bo'lishi mumkin.",
                max_length=13, null=True, unique=True,
                validators=[django.core.validators.RegexValidator(message="Telefon raqami +998XXXXXXXXX formatida bo'lishi kerak.", regex="^\\+998\\d{9}$")],
                verbose_name="Telefon",
            ),
        ),
        migrations.RunPython(fill_usernames, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="user",
            name="username",
            field=models.CharField(
                error_messages={"unique": "Bu username band."}, max_length=32, unique=True,
                validators=[django.core.validators.RegexValidator("^[a-zA-Z0-9_.]+$", "Faqat lotin harflari, raqamlar, _ va . ruxsat etiladi.")],
                verbose_name="Username",
            ),
        ),
        migrations.AlterField(
            model_name="user",
            name="email",
            field=models.EmailField(
                blank=True, error_messages={"unique": "Bu email ro'yxatdan o'tgan."}, max_length=254, null=True, unique=True,
                verbose_name="Email",
            ),
        ),
    ]
