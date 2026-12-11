import re
from decimal import Decimal

from django.contrib.auth.base_user import BaseUserManager
from django.contrib.auth.models import AbstractUser
from django.core.validators import RegexValidator
from django.db import models, transaction
from django.db.models import F
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel

def user_fk(*, related_name, verbose_name, null=True, one_to_one=False, **extra):
    """
    User ga ishora. Loyiha avval ikki bazada ishlagan, shuning uchun FOREIGN KEY cheklovsiz:
    db_constraint=False, on_delete=DO_NOTHING (o'chirishda tozalash — apps.accounts.signals.cleanup_user_rows).
    """
    from django.conf import settings

    cls = models.OneToOneField if one_to_one else models.ForeignKey
    return cls(
        settings.AUTH_USER_MODEL, on_delete=models.DO_NOTHING, db_constraint=False,
        null=null, blank=null, related_name=related_name, verbose_name=verbose_name, **extra,
    )


phone_validator = RegexValidator(
    regex=r"^\+998\d{9}$",
    message="Telefon raqami +998XXXXXXXXX formatida bo'lishi kerak.",
)


class UserManager(BaseUserManager):
    """
    Login sifatida `username` ishlatiladi, lekin foydalanuvchi email yoki telefon bilan ham kira oladi
    (apps.accounts.backends.IdentifierBackend). Username berilmasa — avtomatik yaratiladi.
    """

    use_in_migrations = True

    def _create_user(self, username=None, password=None, **extra):
        extra["email"] = self.normalize_email(extra.get("email")) or None
        extra["phone"] = extra.get("phone") or None
        if not username:
            username = generate_username(email=extra["email"], phone=extra["phone"])
        user = self.model(username=username, **extra)
        user.set_password(password)  # password=None — parolsiz (faqat bot / ijtimoiy tarmoq orqali kiradi)
        user.save(using=self._db)
        return user

    def create_user(self, username=None, password=None, **extra):
        extra.setdefault("role", User.Role.CUSTOMER)
        extra.setdefault("is_superuser", False)
        return self._create_user(username, password, **extra)

    def create_superuser(self, username=None, password=None, **extra):
        extra["role"] = User.Role.SUPER_ADMIN
        extra["is_superuser"] = True
        return self._create_user(username, password, **extra)

    def get_by_natural_key(self, username):
        return self.get(username__iexact=username)


def generate_username(email=None, phone=None, base=None):
    """aziz@mail.uz → "aziz", +998901234567 → "u901234567". Band bo'lsa raqam qo'shiladi: aziz2, aziz3..."""
    if not base:
        if email:
            base = email.split("@")[0]
        elif phone:
            base = "u" + phone[-9:]
        else:
            base = "user"
    base = re.sub(r"[^a-z0-9_.]", "", base.lower())[:24] or "user"
    candidate, n = base, 1
    while User.objects.filter(username__iexact=candidate).exists():
        n += 1
        candidate = f"{base}{n}"
    return candidate


def generate_referral_code() -> str:
    """8 ta belgi, chalkash harflarsiz (0/O, 1/I yo'q)."""
    import secrets

    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    while True:
        code = "".join(secrets.choice(alphabet) for _i in range(8))
        if not User.objects.filter(referral_code=code).exists():
            return code


class User(AbstractUser):
    """
    Sayt va Telegram bot uchun yagona foydalanuvchi.
    Kirish: username, email yoki telefon + parol (yoki Telegram / Google / Apple).
    Botda kontakt ulashilganda telefon raqami bo'yicha sayt akkaunti bilan bog'lanadi.
    """

    class Role(models.TextChoices):
        CUSTOMER = "customer", _("Customer")
        COURIER = "courier", _("Courier")
        MANAGER = "manager", _("Manager")
        COOK = "cook", _("Cook")
        COOK_ASSISTANT = "cook_assistant", _("Cook assistant")
        WAITER = "waiter", _("Waiter")
        OTHER = "other", _("Other position")
        SUPER_ADMIN = "super_admin", _("Super Admin")

    username = models.CharField(
        "Username", max_length=32, unique=True,
        validators=[RegexValidator(r"^[a-zA-Z0-9_.]+$", "Faqat lotin harflari, raqamlar, _ va . ruxsat etiladi.")],
        error_messages={"unique": "Bu username band."},
    )
    # unique + null: bir nechta foydalanuvchida bo'sh (NULL) bo'lishi mumkin, to'ldirilganlari takrorlanmaydi
    email = models.EmailField("Email", unique=True, null=True, blank=True, error_messages={"unique": "Bu email ro'yxatdan o'tgan."})
    # Raqam mijozlar orasida va xodimlar orasida alohida noyob (Meta.constraints): xodim o'z shaxsiy raqami bilan
    # "Mijoz kirishi" (SMS) orqali alohida mijoz profiliga kira oladi, ish paneliga esa — login + parol bilan.
    phone = models.CharField(
        "Telefon", max_length=13, null=True, blank=True, db_index=True, validators=[phone_validator],
        help_text="Buyurtma berishda majburiy. Google/Apple orqali kirganlarda bo'sh bo'lishi mumkin.",
    )
    role = models.CharField("Rol", max_length=20, choices=Role.choices, default=Role.CUSTOMER, db_index=True)
    # "Boshqa lavozim" (yoki aniqlashtirish): masalan "Kassir", "Farrosh"
    position = models.CharField("Lavozim (qo'lda)", max_length=60, blank=True)
    # Xodim qaysi filialda ishlaydi (Super Admin — hamma filial, branch bo'sh). Filial default bazada — cheklovsiz FK.
    branch = models.ForeignKey(
        "branches.Branch", on_delete=models.DO_NOTHING, db_constraint=False, null=True, blank=True,
        related_name="+", verbose_name="Filial",
    )
    # Vaqtinchalik (1 martalik) parol bilan yaratilgan / tiklangan: birinchi kirishda yangi parol majburiy
    must_change_password = models.BooleanField("Parolni almashtirish shart", default=False)
    password_changed_at = models.DateTimeField("Parol o'zgargan", null=True, blank=True)
    created_by = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="+", verbose_name="Kim yaratdi"
    )
    birth_date = models.DateField("Tug'ilgan sana", null=True, blank=True)

    class Gender(models.TextChoices):
        MALE = "male", _("Male")
        FEMALE = "female", _("Female")

    gender = models.CharField("Jinsi", max_length=6, choices=Gender.choices, blank=True)
    # Raqam 180 kun nofaol bo'lib, boshqa odamga o'tganda (apps.accounts.phone_auth.recycle_phone) eski raqam shu yerda qoladi
    previous_phone = models.CharField("Oldingi telefon (arxiv)", max_length=13, blank=True)
    # Kuryer: "Online" bo'lsagina unga buyurtma biriktiriladi
    is_online = models.BooleanField("Online (kuryer)", default=False)
    online_changed_at = models.DateTimeField("Online holati o'zgargan", null=True, blank=True)

    telegram_id = models.BigIntegerField("Telegram ID", unique=True, null=True, blank=True)
    telegram_username = models.CharField("Telegram username", max_length=64, blank=True)
    # Kuryer boti (bot/courier_bot.py) ga /login bilan ulangan Telegram. Asosiy (mijoz) botdagi telegram_id dan alohida:
    # kuryer o'z Telegrami bilan asosiy botda oddiy mijoz bo'lib ham qola oladi.
    courier_tg_id = models.BigIntegerField("Kuryer boti Telegram ID", unique=True, null=True, blank=True)
    # "Google bilan kirish": Google hisobining o'zgarmas ID si (token "sub" maydoni). Faqat mijozlar.
    google_sub = models.CharField("Google ID", max_length=64, unique=True, null=True, blank=True)
    language = models.CharField(
        "Til", max_length=2, default="uz", choices=[("uz", "O'zbekcha"), ("ru", "Русский"), ("en", "English")]
    )

    # Telefon SMS kod (apps.accounts.otp) yoki Telegram kontakti (imzolangan) orqali tasdiqlangan vaqt
    phone_verified_at = models.DateTimeField("Telefon tasdiqlangan", null=True, blank=True)

    # "Do'stingni taklif qil": shaxsiy kod (?ref=KOD) va kim taklif qilgani (apps.orders.referral)
    referral_code = models.CharField("Taklif kodi", max_length=12, unique=True, null=True, blank=True)
    referred_by = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="referrals", verbose_name="Kim taklif qilgan"
    )
    referral_rewarded = models.BooleanField("Taklif bonusi berilgan", default=False)

    # Keshbek balansi. Faqat BonusTransaction.apply() orqali o'zgartiriladi.
    # Oferta va Maxfiylik siyosatiga rozilik (buyurtma berish — ofertani qabul qilish): qaysi versiyaga, qachon
    terms_version = models.CharField("Rozi bo'lgan hujjatlar versiyasi", max_length=60, blank=True)
    terms_accepted_at = models.DateTimeField("Rozilik vaqti", null=True, blank=True)

    bonus_balance = models.DecimalField("Bonus balansi", max_digits=12, decimal_places=2, default=0)

    USERNAME_FIELD = "username"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["email"]

    objects = UserManager()

    class Meta:
        verbose_name = "Foydalanuvchi"
        verbose_name_plural = "Foydalanuvchilar"
        constraints = [
            models.UniqueConstraint(
                fields=["phone"], condition=models.Q(role="customer"), name="uniq_customer_phone",
                violation_error_message="Bu telefon raqami boshqa mijozga tegishli.",
            ),
            models.UniqueConstraint(
                fields=["phone"], condition=~models.Q(role="customer"), name="uniq_staff_phone",
                violation_error_message="Bu telefon raqami boshqa xodimga tegishli.",
            ),
        ]

    def __str__(self):
        return f"{self.get_full_name() or self.username} ({self.get_role_display()})"

    def save(self, *args, **kwargs):
        # Bo'sh satrlar NULL bo'lib saqlanadi, aks holda unique cheklov ikkinchi bo'sh qiymatda yiqiladi
        self.email = (self.email or "").strip().lower() or None
        self.phone = (self.phone or "").strip() or None
        if not self.referral_code and self.role == self.Role.CUSTOMER:
            self.referral_code = generate_referral_code()
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = {*kwargs["update_fields"], "referral_code"}
        # Rol — yagona manba. Django admin'ga faqat Super Admin kiradi va unda to'liq huquq bor
        # (TZ: menejer va kuryer o'z panellarida ishlaydi, narx va xodimlarga tegolmaydi).
        self.is_staff = self.is_superuser = self.role == self.Role.SUPER_ADMIN
        super().save(*args, **kwargs)

    # ---- Rollar ----
    @property
    def is_super_admin(self):
        return self.role == self.Role.SUPER_ADMIN

    @property
    def is_manager(self):
        return self.role == self.Role.MANAGER

    @property
    def is_courier(self):
        return self.role == self.Role.COURIER

    @property
    def is_customer(self):
        return self.role == self.Role.CUSTOMER

    @property
    def is_kitchen_staff(self):
        return self.role in (self.Role.COOK, self.Role.COOK_ASSISTANT)

    @property
    def position_display(self):
        """Ro'yxatlarda: "Boshqa" lavozim uchun qo'lda yozilgani, aks holda rol nomi (+ aniqlashtirish)."""
        if self.role == self.Role.OTHER and self.position:
            return self.position
        label = str(self.get_role_display())
        return f"{label} · {self.position}" if self.position else label

    @property
    def is_employee(self):
        """Xodim (Audit Log'ga harakatlari yoziladi)."""
        return self.role != self.Role.CUSTOMER

    @property
    def display_name(self):
        return self.get_full_name() or self.first_name or self.username

    @property
    def initials(self):
        parts = [p for p in self.display_name.split() if p][:2]
        return "".join(p[0].upper() for p in parts) or "U"


class Address(TimeStampedModel):
    """Mijozning saqlangan manzillari (xaritadan tanlanadi)."""

    user = user_fk(related_name="addresses", verbose_name="Foydalanuvchi", null=False)
    title = models.CharField("Nomi", max_length=50, default="Uy", help_text="Masalan: Uy, Ish")
    address_text = models.CharField("Manzil", max_length=255)
    latitude = models.DecimalField("Kenglik", max_digits=9, decimal_places=6)
    longitude = models.DecimalField("Uzunlik", max_digits=9, decimal_places=6)
    entrance = models.CharField("Podyezd", max_length=10, blank=True)
    floor = models.CharField("Qavat", max_length=10, blank=True)
    apartment = models.CharField("Xonadon", max_length=10, blank=True)
    comment = models.CharField("Kuryer uchun izoh", max_length=255, blank=True)
    is_default = models.BooleanField("Asosiy manzil", default=False)
    # Raqam yangi egaga o'tganda eski egasining manzillari arxivlanadi (checkout va kabinetda ko'rinmaydi)
    is_archived = models.BooleanField("Arxivlangan", default=False, db_index=True)
    archived_at = models.DateTimeField("Arxivlangan vaqti", null=True, blank=True)

    class Meta:
        verbose_name = "Manzil"
        verbose_name_plural = "Manzillar"
        ordering = ("-is_default", "-created_at")

    def __str__(self):
        return f"{self.title}: {self.address_text}"

    def save(self, *args, **kwargs):
        if self.is_default:
            Address.objects.filter(user=self.user, is_default=True).exclude(pk=self.pk).update(is_default=False)
        super().save(*args, **kwargs)


class BonusTransaction(TimeStampedModel):
    """Bonus ballar harakati tarixi: yig'ildi (+) yoki sarflandi (-)."""

    class Type(models.TextChoices):
        EARN = "earn", "Keshbek (yig'ildi)"
        SPEND = "spend", "Buyurtmaga sarflandi"
        REFUND = "refund", "Bekor qilingan buyurtma uchun qaytarildi"
        MANUAL = "manual", "Admin tomonidan"
        REFERRAL = "referral", "Do'stni taklif qilgani uchun"

    user = user_fk(related_name="bonus_transactions", verbose_name="Foydalanuvchi", null=False)
    order = models.ForeignKey(
        "orders.Order", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="bonus_transactions", verbose_name="Buyurtma",
    )
    type = models.CharField("Turi", max_length=10, choices=Type.choices)
    amount = models.DecimalField("Miqdor", max_digits=12, decimal_places=2, help_text="Musbat — qo'shildi, manfiy — yechildi.")
    comment = models.CharField("Izoh", max_length=255, blank=True)

    class Meta:
        verbose_name = "Bonus harakati"
        verbose_name_plural = "Bonus harakatlari"
        ordering = ("-created_at",)

    def __str__(self):
        return f"{self.user.username}: {self.amount:+}"

    @classmethod
    def apply(cls, user, amount: Decimal, type_: str, order=None, comment=""):
        """Tranzaksiyani yozadi va balansni atomar tarzda (bitta tranzaksiyada) yangilaydi."""
        from apps.core.db import atomic_all

        with atomic_all():
            tx = cls.objects.create(user=user, order=order, type=type_, amount=amount, comment=comment)
            User.objects.filter(pk=user.pk).update(bonus_balance=F("bonus_balance") + amount)
            user.refresh_from_db(fields=["bonus_balance"])
        return tx
