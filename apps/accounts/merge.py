"""
Telegram (Mini App) orqali parolsiz ochilgan mijoz profiliga email bog'lash:

1) Email hech kimda yo'q → shu profilga email + yangi parol yoziladi: endi saytga ham shu email/parol bilan kiradi.
2) Email saytdagi boshqa MIJOZ profiliga tegishli → o'sha profilning PAROLI to'g'ri bo'lsa (egalik isboti),
   Telegram profili sayt profiliga qo'shiladi: buyurtmalar, keshbek, manzillar, sevimlilar, sharhlar ko'chiriladi,
   Telegram ID sayt profiliga o'tadi, bo'sh qolgan Telegram profili o'chiriladi.
"""
from decimal import Decimal

from django.contrib.auth import password_validation
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.utils.translation import gettext as _

from apps.core.db import atomic_all

from .models import Address, BonusTransaction, User


class MergeError(Exception):
    pass


# Parolni taxmin qilishdan himoya: begona profil parolini tekshirish urinishlari cheklanadi.
# Hisob ham nishon profil (email egasi), ham urinayotgan profil bo'yicha — ko'p Telegram profili ochib ham aylanib bo'lmaydi.
LINK_FAIL_LIMIT = 5
LINK_FAIL_WINDOW = 15 * 60


def _fail_keys(user: User, owner: User) -> tuple[str, str]:
    return f"link-email-fail:target:{owner.pk}", f"link-email-fail:user:{user.pk}"


def _locked(keys) -> bool:
    return any((cache.get(k) or 0) >= LINK_FAIL_LIMIT for k in keys)


def _register_failure(keys) -> None:
    for k in keys:
        if not cache.add(k, 1, timeout=LINK_FAIL_WINDOW):
            try:
                cache.incr(k)
            except ValueError:
                cache.add(k, 1, timeout=LINK_FAIL_WINDOW)


def link_email(user: User, *, email: str, password: str, password2: str = "") -> User:
    try:
        validate_email(email)
    except ValidationError:
        raise MergeError(_("Enter a valid email, e.g. you@mail.com")) from None
    if not password:
        raise MergeError(_("Enter your password"))
    if user.email:
        raise MergeError(_("An email is already linked to your profile."))

    owner = User.objects.filter(email__iexact=email).exclude(pk=user.pk).first()
    if owner is None:
        if password != password2:
            raise MergeError(_("Passwords do not match."))
        try:
            password_validation.validate_password(password, User(email=email, first_name=user.first_name))
        except ValidationError as exc:
            raise MergeError(" ".join(exc.messages)) from None
        user.email = email
        user.set_password(password)
        user.save(update_fields=["email", "password"])
        return user

    # Email boshqa profilda: parol bilan egalik isbotlanadi
    keys = _fail_keys(user, owner)
    if _locked(keys):
        raise MergeError(_("Too many attempts. Please try again in 15 minutes."))
    if not owner.is_customer or not owner.is_active or not owner.check_password(password):
        _register_failure(keys)
        raise MergeError(_("This email is registered. Enter the password of that account to merge them."))
    for k in keys:
        cache.delete(k)
    if owner.telegram_id and owner.telegram_id != user.telegram_id:
        raise MergeError(_("That account is already linked to another Telegram."))
    return merge_into(user, owner)


def merge_into(source: User, target: User) -> User:
    """source (Telegram profili) → target (sayt profili). source o'chiriladi."""
    from apps.catalog.models import Favorite, ProductReview
    from apps.orders.models import AbandonedCart, Order

    with atomic_all():
        source = User.objects.select_for_update().get(pk=source.pk)
        target = User.objects.select_for_update().get(pk=target.pk)
        Order.objects.filter(user_id=source.pk).update(user=target)
        Address.objects.filter(user_id=source.pk).update(user=target)
        BonusTransaction.objects.filter(user_id=source.pk).update(user=target)
        taken = set(Favorite.objects.filter(user_id=target.pk).values_list("product_id", flat=True))
        Favorite.objects.filter(user_id=source.pk).exclude(product_id__in=taken).update(user=target)
        ProductReview.objects.filter(user_id=source.pk).update(user=target)
        if AbandonedCart.objects.filter(user_id=target.pk).exists():
            AbandonedCart.objects.filter(user_id=source.pk).delete()
        else:
            AbandonedCart.objects.filter(user_id=source.pk).update(user=target)

        tg_id, tg_username = source.telegram_id, source.telegram_username
        balance = Decimal(source.bonus_balance)
        phone = source.phone
        source.telegram_id = None
        source.phone = None
        source.save(update_fields=["telegram_id", "phone"])
        target.telegram_id = tg_id
        target.telegram_username = target.telegram_username or tg_username
        target.bonus_balance = Decimal(target.bonus_balance) + balance
        if not target.phone and phone:
            target.phone = phone
        target.save(update_fields=["telegram_id", "telegram_username", "bonus_balance", "phone"])
        source.delete()  # pre_delete: qolgan bog'liq qatorlar (endi yo'q) tozalanadi
    return target
