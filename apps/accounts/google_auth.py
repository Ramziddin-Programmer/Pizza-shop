"""
"Google bilan kirish" (mijozlar): brauzer Google Identity Services orqali ID token (JWT) oladi,
server uning imzosini Google kalitlari bilan tekshiradi (google-auth) va mijoz profilini topadi / yaratadi.
Parol yo'q — egalikni Google tasdiqlaydi. Xodimlar bu yo'l bilan kira olmaydi (faqat login-parol).
"""
from django.conf import settings
from django.utils.translation import gettext as _

from apps.core.db import atomic_all

from .models import User, generate_username

GOOGLE_ISSUERS = {"accounts.google.com", "https://accounts.google.com"}


class GoogleAuthError(Exception):
    pass


def is_configured() -> bool:
    return bool(settings.GOOGLE_CLIENT_ID)


def verify_credential(credential: str) -> dict:
    """ID tokenni tekshiradi: imzo, muddat, auditoriya (bizning Client ID), chiqaruvchi va tasdiqlangan email."""
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token

    if not is_configured():
        raise GoogleAuthError(_("Google sign-in is not configured yet."))
    if not credential or len(credential) > 4096:
        raise GoogleAuthError(_("Google authorization failed. Please try again."))
    try:
        info = id_token.verify_oauth2_token(credential, google_requests.Request(), settings.GOOGLE_CLIENT_ID, clock_skew_in_seconds=10)
    except Exception as e:  # noto'g'ri imzo, muddati o'tgan, boshqa ilova uchun token, tarmoq xatosi
        raise GoogleAuthError(_("Google authorization failed. Please try again.")) from e
    if info.get("iss") not in GOOGLE_ISSUERS or not info.get("sub"):
        raise GoogleAuthError(_("Google authorization failed. Please try again."))
    if not info.get("email") or not info.get("email_verified"):
        raise GoogleAuthError(_("Your Google account email is not verified."))
    return info


def link_google_user(info: dict, current_user: User | None = None) -> User:
    """
    1) google_sub bo'yicha — oldin Google bilan kirgan mijoz;
    2) shu email bilan ro'yxatdan o'tgan mijoz — Google unga FAQAT egalik isbotlangan bo'lsa ulanadi:
       - mijoz hozir o'sha profilga (parol / Telegram bilan) kirgan bo'lsa, yoki
       - profilda boshqa kirish usuli (parol, Telegram) yo'q bo'lsa.
       Saytda email tasdiqlanmaydi: begona odam qurbonning emaili bilan oldindan parolli profil ochib qo'yishi mumkin
       ("pre-hijacking"). Shuning uchun parolli / Telegramli profilga Google avtomatik ulanmaydi.
    3) aks holda — yangi mijoz profili (parolsiz).
    """
    sub = str(info["sub"])[:64]
    email = str(info["email"]).strip().lower()[:254]
    with atomic_all():
        user = User.objects.select_for_update().filter(google_sub=sub).first()
        if user is None:
            user = User.objects.select_for_update().filter(email__iexact=email).first()
            if user is not None:
                if user.is_employee:
                    raise GoogleAuthError(_("Staff accounts sign in with login and password only."))
                if user.google_sub and user.google_sub != sub:
                    raise GoogleAuthError(_("This email is already linked to another Google account."))
                owner_logged_in = current_user is not None and current_user.is_authenticated and current_user.pk == user.pk
                if not owner_logged_in and (user.has_usable_password() or user.telegram_id):
                    raise GoogleAuthError(
                        _("This email is already registered. Log in with your password first, then sign in with Google to link it.")
                    )
                user.google_sub = sub
                fields = ["google_sub"]
                if not user.first_name and info.get("given_name"):
                    user.first_name = str(info["given_name"])[:150]
                    fields.append("first_name")
                if not user.last_name and info.get("family_name"):
                    user.last_name = str(info["family_name"])[:150]
                    fields.append("last_name")
                user.save(update_fields=fields)
                return user
            user = User(
                username=generate_username(base=email.split("@")[0]),
                email=email,
                google_sub=sub,
                first_name=str(info.get("given_name") or info.get("name") or "")[:150],
                last_name=str(info.get("family_name") or "")[:150],
                role=User.Role.CUSTOMER,
            )
            user.set_unusable_password()
            user.save()
        elif user.is_employee:
            raise GoogleAuthError(_("Staff accounts sign in with login and password only."))
        return user
