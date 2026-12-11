from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver

from .models import AuditLog
from .services import ANONYMOUS, log_action


@receiver(user_logged_in)
def on_login(sender, request, user, **kwargs):
    # Mijozlarning har bir kirishi jurnalni to'ldirib yubormasligi uchun faqat xodimlar yoziladi
    if getattr(user, "is_employee", False):
        log_action(AuditLog.Action.LOGIN, user, actor=user, request=request)


@receiver(user_logged_out)
def on_logout(sender, request, user, **kwargs):
    if user is not None and getattr(user, "is_employee", False):
        log_action(AuditLog.Action.LOGOUT, user, actor=user, request=request)


try:
    from axes.signals import user_locked_out
except ImportError:  # pragma: no cover
    user_locked_out = None

if user_locked_out is not None:
    @receiver(user_locked_out)
    def on_locked_out(sender, request=None, username=None, ip_address=None, **kwargs):
        log_action(
            AuditLog.Action.LOCKOUT, None, actor=ANONYMOUS, request=request,
            object_repr=str(username or "")[:100], note="5 ta xato urinish — 15 daqiqa blok",
        )


@receiver(user_login_failed)
def on_login_failed(sender, credentials, request=None, **kwargs):
    identifier = credentials.get("identifier") or credentials.get("username") or ""
    # Kim urinayotgani noma'lum: so'rovdagi (ehtimol boshqa) foydalanuvchi emas, kiritilgan login yoziladi
    log_action(AuditLog.Action.LOGIN_FAILED, None, actor=ANONYMOUS, request=request, object_repr=str(identifier)[:100])
