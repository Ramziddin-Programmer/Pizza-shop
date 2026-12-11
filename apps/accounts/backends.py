import re

from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend

User = get_user_model()


def normalize_phone(value: str) -> str | None:
    """'90 123 45 67', '998901234567', '+998 (90) 123-45-67' → '+998901234567'. Telefon bo'lmasa — None."""
    digits = re.sub(r"\D", "", value or "")
    if len(digits) == 9:
        digits = "998" + digits
    if len(digits) == 12 and digits.startswith("998"):
        return "+" + digits
    return None


def find_user(identifier: str):
    """Email, telefon yoki username bo'yicha foydalanuvchini topadi (katta-kichik harf farqsiz)."""
    identifier = (identifier or "").strip()
    if not identifier:
        return None
    if "@" in identifier:
        lookup = {"email__iexact": identifier}
    elif (phone := normalize_phone(identifier)) and not re.search(r"[a-zA-Z]", identifier):
        lookup = {"phone": phone}
    else:
        lookup = {"username__iexact": identifier}
    return User.objects.filter(**lookup).first()


class IdentifierBackend(ModelBackend):
    """
    Bitta universal maydon: email, username yoki telefon + parol.
    Admin login sahifasi `username` yuboradi — u ham shu yerdan o'tadi.
    """

    def authenticate(self, request, identifier=None, password=None, username=None, **kwargs):
        identifier = identifier or username or kwargs.get(User.USERNAME_FIELD)
        if not identifier or password is None:
            return None
        user = find_user(identifier)
        phone = normalize_phone(identifier) if "@" not in identifier and not re.search(r"[a-zA-Z]", identifier) else None
        if phone:
            # Bitta raqam: xodimning ish hisobi va uning shaxsiy mijoz profili — avval xodim hisobi tekshiriladi
            candidates = sorted(User.objects.filter(phone=phone), key=lambda u: u.role == User.Role.CUSTOMER)
            user = next((u for u in candidates if u.check_password(password)), candidates[0] if candidates else None)
        if user is None:
            # Vaqt bo'yicha farqni yo'qotish: foydalanuvchi bor-yo'qligini javob tezligidan bilib bo'lmasin
            User().set_password(password)
            return None
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
