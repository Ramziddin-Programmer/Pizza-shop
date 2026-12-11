"""Production sozlamalarini tekshirish: `python manage.py check --deploy` (va har ishga tushishda) ogohlantiradi."""
from django.conf import settings
from django.core.checks import Tags, Warning, register


@register(Tags.security, deploy=True)
def pizzashop_deploy_checks(app_configs, **kwargs):
    issues = []
    if settings.PHONE_VERIFICATION_REQUIRED and settings.SMS_BACKEND == "eskiz" and not (settings.ESKIZ_EMAIL and settings.ESKIZ_PASSWORD):
        issues.append(Warning(
            "SMS sozlanmagan: telefon tasdiqlash yoqilgan, lekin ESKIZ_EMAIL / ESKIZ_PASSWORD bo'sh — mijozlar buyurtma bera olmaydi.",
            hint="Eskiz.uz kalitlarini .env ga yozing yoki PHONE_VERIFICATION_REQUIRED=False qiling.",
            id="pizzashop.W001",
        ))
    if settings.SMS_BACKEND == "console" and not settings.DEBUG:
        issues.append(Warning(
            "SMS_BACKEND=console productionda: kodlar mijozga yuborilmaydi, faqat logga yoziladi.",
            hint="SMS_BACKEND=eskiz qiling.", id="pizzashop.W002",
        ))
    if not settings.DEBUG and "locmem" in settings.CACHES["default"]["BACKEND"].lower():
        issues.append(Warning(
            "REDIS_URL yo'q: kesh har bir jarayon ichida alohida — SMS kodlar va rate limit workerlar orasida bo'linmaydi.",
            hint="REDIS_URL=redis://... qo'shing (docker-compose o'zi beradi).", id="pizzashop.W003",
        ))
    if not settings.DEBUG and settings.ESKIZ_TEST_MODE:
        issues.append(Warning(
            "ESKIZ_TEST_MODE=True: SMS kodlar mijozga yuborilmaydi, saytda ko'rsatiladi — yolg'on buyurtmadan himoya YO'Q.",
            hint="Eskiz akkaunti faollashgach va shablon tasdiqlangach ESKIZ_TEST_MODE=False qiling.", id="pizzashop.W004",
        ))
    if not settings.DEBUG and "InMemory" in settings.CHANNEL_LAYERS["default"]["BACKEND"]:
        issues.append(Warning(
            "REDIS_URL yo'q: WebSocket hodisalari faqat bitta jarayon ichida — botdagi o'zgarishlar panellarga darhol bormaydi.",
            hint="REDIS_URL=redis://... qo'shing.", id="pizzashop.W005",
        ))
    if not settings.DEBUG and not settings.EMAIL_ENABLED:
        issues.append(Warning(
            "Email sozlanmagan (EMAIL_HOST bo'sh): Super Admin parolini email orqali tiklay olmaydi.",
            hint="EMAIL_HOST / EMAIL_HOST_USER / EMAIL_HOST_PASSWORD ni .env ga yozing (docs/DEPLOY.md → Email). "
                 "Tekshirish: python manage.py sendtestemail siz@mail.uz",
            id="pizzashop.W006",
        ))
    if not settings.DEBUG and not settings.SENTRY_DSN and not settings.TELEGRAM_ALERT_CHAT_ID:
        issues.append(Warning(
            "Xatolarni kuzatish o'chiq: SENTRY_DSN ham, TELEGRAM_ALERT_CHAT_ID ham yo'q — saytdagi xatolar haqida hech kim bilmaydi.",
            hint="Kamida bittasini .env ga yozing (docs/DEPLOY.md → Monitoring).",
            id="pizzashop.W007",
        ))
    return issues
