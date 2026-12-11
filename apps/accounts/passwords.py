"""
Bir martalik vaqtinchalik parollar.

- Super Admin / Menejer xodim yaratganda yoki "Parolni tiklash" bosganda tizim tasodifiy parol generatsiya qiladi;
- parol ekranda FAQAT BIR MARTA ko'rsatiladi (bazada — faqat Argon2 xeshi, sessiya / xabarlarda saqlanmaydi);
- xodim shu parol bilan kirgach, yangi shaxsiy parol o'rnatmaguncha boshqa sahifaga o'ta olmaydi
  (apps.accounts.middleware.ForcePasswordChangeMiddleware).
"""
import secrets

from django.utils import timezone

# Chalkash belgilar yo'q (0/O, 1/l/I): telefonda o'qib berish oson
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghjkmnpqrstuvwxyz23456789"


def generate_temporary_password(groups: int = 3, size: int = 4) -> str:
    """Masalan: "Kx7m-Pq4t-Zr9a" (12 belgi, ~69 bit entropiya)."""
    while True:
        raw = "".join(secrets.choice(ALPHABET) for _ in range(groups * size))
        # Kamida bitta katta, kichik harf va raqam
        if any(c.isupper() for c in raw) and any(c.islower() for c in raw) and any(c.isdigit() for c in raw):
            return "-".join(raw[i:i + size] for i in range(0, len(raw), size))


def issue_temporary_password(user) -> str:
    """Yangi vaqtinchalik parol: xeshlab saqlaydi, must_change_password=True. Ochiq parolni qaytaradi (faqat ko'rsatish uchun)."""
    password = generate_temporary_password()
    user.set_password(password)
    user.must_change_password = True
    user.password_changed_at = timezone.now()
    user.save()
    return password


def set_personal_password(user, raw_password: str) -> None:
    user.set_password(raw_password)
    user.must_change_password = False
    user.password_changed_at = timezone.now()
    user.save(update_fields=["password", "must_change_password", "password_changed_at"])
