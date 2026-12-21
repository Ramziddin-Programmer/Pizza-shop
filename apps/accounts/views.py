"""
Log in / Sign up / Forgot password modali uchun JSON endpoint'lar.
Frontend: templates/partials/auth_modal.html + static/js/app.js (Alpine.store("auth")).
"""
import json
import logging
import smtplib

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, password_validation, update_session_auth_hash
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.auth.views import PasswordResetCompleteView, PasswordResetConfirmView
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.translation import get_language
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.core.ratelimit import ratelimit

from .backends import normalize_phone
from .models import User
from .passwords import set_personal_password
from .roles import panel_url, redirect_for

logger = logging.getLogger(__name__)

MAX_JSON_BYTES = 10_000


def customer_alt_auth(view):
    """Mijozning SMS / parol / Google kirishi: CUSTOMER_TELEGRAM_ONLY=True bo'lsa yopiq (faqat Telegram orqali)."""
    from functools import wraps

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if settings.CUSTOMER_TELEGRAM_ONLY:
            return JsonResponse({"ok": False, "errors": {"form": _("Please log in with Telegram.")}}, status=404)
        return view(request, *args, **kwargs)

    return wrapper


def user_payload(user):
    """Frontendga (navbar, modal) beriladigan ma'lumot. Hech qanday maxfiy maydon yo'q."""
    if user is None or not user.is_authenticated:
        return None
    return {
        "name": user.display_name,
        "initials": user.initials,
        "login": user.email or user.username,
        "role": user.role,
        "bonus": float(user.bonus_balance),
        # Checkout formasini oldindan to'ldirish uchun (faqat egasining o'ziga beriladi)
        "phone": user.phone or "",
        "phoneVerified": bool(user.phone and user.phone_verified_at),
        "isStaff": user.is_employee,
    }


def read_json(request):
    if len(request.body) > MAX_JSON_BYTES:
        return {}
    try:
        data = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def errors_response(errors, status=400):
    return JsonResponse({"ok": False, "errors": errors}, status=status)


def lockout_response(request, original_response=None, credentials=None):
    """django-axes: 5 ta xato urinishdan keyin 15 daqiqa blok."""
    from django.conf import settings
    from django.http import HttpResponse

    if request.path.startswith("/" + settings.ADMIN_URL):  # Django admin — HTML forma, JSON emas
        return HttpResponse(
            _("Too many failed attempts. Please try again in 15 minutes or reset your password."),
            status=429, content_type="text/plain; charset=utf-8",
        )
    return errors_response(
        {"form": _("Too many failed attempts. Please try again in 15 minutes or reset your password.")},
        status=429,
    )


@sensitive_post_parameters()
@require_POST
def login_view(request):
    data = read_json(request)
    identifier = str(data.get("identifier", "")).strip()[:254]
    password = str(data.get("password", ""))[:256]
    remember = bool(data.get("remember", True))

    errors = {}
    if not identifier:
        errors["identifier"] = _("Enter your login") if data.get("staff") else _("Enter your email or username")
    if not password:
        errors["password"] = _("Enter your password")
    if errors:
        return errors_response(errors)

    user = authenticate(request, identifier=identifier, password=password)
    if getattr(request, "axes_locked_out", False):
        return lockout_response(request)
    staff_only = data.get("staff") or settings.CUSTOMER_TELEGRAM_ONLY
    if user is None or (staff_only and not user.is_employee):
        # "Xodimlar kirishi" tabi: mijoz hisobi bu yerdan kira olmaydi (mijozlar — telefon + SMS kod)
        return errors_response({"form": _("Incorrect login or password.")})

    login(request, user)
    start_session(request, user, remember)
    return JsonResponse({
        "ok": True,
        "user": user_payload(user),
        "redirect": after_login_url(request, user, data.get("next")),
    })


def start_session(request, user, remember=True):
    """"Meni eslab qol" belgilanmasa — brauzer yopilguncha. Xodimlar sessiyasi qisqa (STAFF_SESSION_AGE)."""
    if user.is_employee:
        request.session.set_expiry(settings.STAFF_SESSION_AGE if remember else 0)
    else:
        request.session.set_expiry(None if remember else 0)


def after_login_url(request, user, next_url=None):
    if user.must_change_password:
        return reverse("accounts:password_change")
    if user.is_employee:
        # Xodim mijoz sahifasiga (?next=/) qaytmaydi — faqat o'z paneli yoki xavfsiz ichki sahifa
        target = redirect_for(request, user, next_url)
        home = reverse("core:home")
        return panel_url(user) if not target or target in (home, home.rstrip("/") or "/") else target
    return redirect_for(request, user, next_url)


@customer_alt_auth
@sensitive_post_parameters()
@require_POST
def signup_view(request):
    data = read_json(request)
    name = str(data.get("name", "")).strip()[:150]
    email = str(data.get("email", "")).strip().lower()[:254]
    raw_phone = str(data.get("phone", "")).strip()[:32]
    password = str(data.get("password", ""))[:256]

    errors = {}
    if len(name) < 2:
        errors["name"] = _("Enter your name")
    try:
        validate_email(email)
    except ValidationError:
        errors["email"] = _("Enter a valid email, e.g. you@mail.com")
    else:
        if User.objects.filter(email__iexact=email).exists():
            errors["email"] = _("This email is already registered. Log in instead.")
    phone = normalize_phone(raw_phone) if raw_phone else None
    if not raw_phone:
        errors["phone"] = _("Enter your phone number")
    elif not phone:
        errors["phone"] = _("Use the format +998 90 123 45 67")
    elif User.objects.filter(phone=phone, role=User.Role.CUSTOMER).exists():
        errors["phone"] = _("This phone number is already registered.")
    if not errors.get("email"):
        try:
            password_validation.validate_password(password, User(email=email, first_name=name))
        except ValidationError as exc:
            errors["password"] = " ".join(exc.messages)
    if errors:
        return errors_response(errors)

    user = User.objects.create_user(
        email=email, phone=phone, password=password, first_name=name, language=get_language() or "uz",
    )
    login(request, user, backend="apps.accounts.backends.IdentifierBackend")
    request.session.set_expiry(None)
    return JsonResponse({"ok": True, "user": user_payload(user), "redirect": None}, status=201)


@require_POST
def password_reset_view(request):
    """Har doim bir xil javob qaytaradi — email ro'yxatdan o'tgan-o'tmaganini bilib bo'lmaydi."""
    data = read_json(request)
    email = str(data.get("email", "")).strip()[:254]
    try:
        validate_email(email)
    except ValidationError:
        return errors_response({"email": _("Enter a valid email, e.g. you@mail.com")})
    if not settings.EMAIL_ENABLED:
        # SMTP sozlanmagan: xat baribir yetib bormaydi — 500 xato o'rniga tushunarli javob
        return errors_response(
            {"form": _("Password reset by email is not available. Ask the Super Admin to reset your password.")},
            status=503,
        )
    form = PasswordResetForm({"email": email})
    if form.is_valid():
        try:
            form.save(
                request=request,
                use_https=request.is_secure(),
                subject_template_name="accounts/emails/password_reset_subject.txt",
                email_template_name="accounts/emails/password_reset_email.txt",
            )
        except (smtplib.SMTPException, OSError):
            # Javob baribir bir xil (email ro'yxatda bor-yo'qligi oshkor bo'lmasin); xato logga va Telegram/Sentry ga
            logger.exception("Parolni tiklash xatini yuborib bo'lmadi (SMTP)")
    return JsonResponse({"ok": True})


@require_POST
def logout_view(request):
    logout(request)
    return JsonResponse({"ok": True})


class ResetConfirmView(PasswordResetConfirmView):
    template_name = "accounts/password_reset_confirm.html"
    success_url = reverse_lazy("accounts:password_reset_complete")


class ResetCompleteView(PasswordResetCompleteView):
    template_name = "accounts/password_reset_complete.html"





# ---------------------------------------------------------------- Telegram orqali kirish

def _telegram_login(request, tg_user: dict, *, webapp: bool):
    from .telegram_auth import TelegramAuthError, link_telegram_user

    try:
        # Saytga parol bilan kirib turgan mijoz "Telegram orqali kirish"ni bossa — Telegram shu profilga ulanadi
        current = None if settings.CUSTOMER_TELEGRAM_ONLY else request.user  # Telegram-only: akkauntlar aralashmaydi
        user = link_telegram_user(tg_user, current=current)
    except TelegramAuthError as e:
        return errors_response({"form": str(e)})
    if not user.is_active:
        return errors_response({"form": _("Your account is disabled.")}, status=403)
    if user.is_employee:
        # Xodimlar parolsiz (Telegram imzosi bilan) kira olmaydi — faqat login-parol: /staff/login/
        return errors_response({"form": _("Staff accounts sign in with login and password only.")}, status=403)
    login(request, user, backend="apps.accounts.backends.IdentifierBackend")
    request.session.set_expiry(None)
    # Bu sessiyadagi buyurtmalar "Telegram Web App" manbasi bilan saqlanadi
    request.session["tg_webapp"] = webapp
    return JsonResponse({
        "ok": True,
        "user": user_payload(user),
        "redirect": redirect_for(request, user, read_json(request).get("next")),
    })


@require_POST
def telegram_webapp_login_view(request):
    """Mini App ochilganda: Telegram.WebApp.initData → imzo tekshiriladi → parolsiz kirish."""
    from .telegram_auth import TelegramAuthError, verify_webapp_init_data

    try:
        tg_user = verify_webapp_init_data(str(read_json(request).get("initData", "")))
    except TelegramAuthError:
        return errors_response({"form": _("Telegram authorization failed. Reopen the app from the bot.")}, status=403)
    return _telegram_login(request, tg_user, webapp=True)


@customer_alt_auth
@require_POST
def google_login_view(request):
    """"Google bilan kirish": Google Identity Services ID tokeni → imzo tekshiriladi → mijoz sifatida kirish."""
    from .google_auth import GoogleAuthError, link_google_user, verify_credential

    data = read_json(request)
    try:
        user = link_google_user(verify_credential(str(data.get("credential", ""))), current_user=request.user)
    except GoogleAuthError as e:
        return errors_response({"form": str(e)}, status=403)
    if not user.is_active:
        return errors_response({"form": _("Your account is disabled.")}, status=403)
    login(request, user, backend="apps.accounts.backends.IdentifierBackend")
    start_session(request, user, remember=True)
    return JsonResponse({"ok": True, "user": user_payload(user), "redirect": redirect_for(request, user, data.get("next"))})


@require_POST
def telegram_widget_login_view(request):
    """Saytdagi "Log in with Telegram": Telegram.Login.auth() natijasi → imzo tekshiriladi → kirish."""
    from .telegram_auth import TelegramAuthError, verify_login_widget

    data = read_json(request).get("auth")
    try:
        tg_user = verify_login_widget(data if isinstance(data, dict) else {})
    except TelegramAuthError:
        return errors_response({"form": _("Telegram authorization failed. Please try again.")}, status=403)
    return _telegram_login(request, tg_user, webapp=False)


@require_POST
def telegram_contact_view(request):
    """Mini App ichida "raqamni ulashish" (requestContact): imzolangan javob → telefon profilga yoziladi."""
    from .telegram_auth import TelegramAuthError, link_telegram_user, verify_webapp_contact

    current = request.user
    if not current.is_authenticated or not current.telegram_id:
        return errors_response({"form": _("Open the app from the Telegram bot.")}, status=403)
    try:
        contact = verify_webapp_contact(str(read_json(request).get("response", "")))
    except TelegramAuthError:
        return errors_response({"form": _("Telegram authorization failed. Reopen the app from the bot.")}, status=403)
    if int(contact["user_id"]) != current.telegram_id:
        return errors_response({"form": _("Please share your own phone number.")}, status=403)
    if not normalize_phone(str(contact["phone_number"])):
        return errors_response({"phone": _("Only Uzbekistan numbers (+998) are supported. Enter your phone in the order form.")})
    try:
        user = link_telegram_user({"id": current.telegram_id}, phone=str(contact["phone_number"]))
    except TelegramAuthError as e:
        return errors_response({"phone": str(e)})
    switched = user.pk != current.pk
    if switched:
        # Raqam saytdagi profilga tegishli edi: Telegram o'sha profilga ko'chirildi — u bilan davom etamiz
        tg_webapp = request.session.get("tg_webapp", True)
        login(request, user, backend="apps.accounts.backends.IdentifierBackend")
        request.session["tg_webapp"] = tg_webapp
    return JsonResponse({"ok": True, "user": user_payload(user), "reload": switched})


# ---------------------------------------------------------------- Xodimlar: alohida kirish sahifasi

@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def staff_login_view(request):
    """/staff/login/ — Super Admin, Menejer, Kuryer va boshqa xodimlar uchun. Mijoz hisobi bu yerdan kira olmaydi."""
    user = request.user
    if request.method == "GET" and user.is_authenticated and user.is_employee and not user.must_change_password             and "switch" not in request.GET:
        return redirect(after_login_url(request, user))
    error, status = "", 200
    identifier = ""
    if request.method == "POST":
        identifier = str(request.POST.get("identifier", "")).strip()[:254]
        password = str(request.POST.get("password", ""))[:256]
        found = authenticate(request, identifier=identifier, password=password) if identifier and password else None
        if getattr(request, "axes_locked_out", False):
            error, status = _("Too many failed attempts. Please try again in 15 minutes or reset your password."), 429
        elif found is None or not found.is_employee:
            error, status = _("Incorrect login or password."), 400
        else:
            if user.is_authenticated and user.pk != found.pk:
                logout(request)  # qurilmadagi oldingi hisob (boshqa xodim / mijoz) sessiyasi to'liq yopiladi
            login(request, found)
            start_session(request, found, remember=request.POST.get("remember") == "on")
            return redirect(after_login_url(request, found, request.GET.get("next")))
    return render(
        request, "accounts/staff_login.html",
        # Email sozlangan bo'lsa — "Parolni email orqali tiklash" (Super Admin uchun yagona yo'l: uning ustida rahbar yo'q)
        {"error": error, "identifier": identifier, "email_reset": settings.EMAIL_ENABLED},
        status=status,
    )


@require_POST
def staff_logout_view(request):
    logout(request)
    return redirect("accounts:staff_login")


# ---------------------------------------------------------------- Yangi shaxsiy parol

@never_cache
@sensitive_post_parameters()
@sensitive_variables("current", "new1", "new2")
@require_http_methods(["GET", "POST"])
def password_change_view(request):
    """
    Majburiy (vaqtinchalik parol bilan birinchi kirish) yoki ixtiyoriy parol almashtirish.
    Joriy parol so'raladi — o'g'irlangan sessiya bilan parolni almashtirib bo'lmaydi.
    """
    user = request.user
    if not user.is_authenticated:
        return redirect(reverse("accounts:staff_login") + "?next=" + request.path)
    errors = {}
    if request.method == "POST":
        current = str(request.POST.get("current", ""))[:256]
        new1 = str(request.POST.get("new1", ""))[:256]
        new2 = str(request.POST.get("new2", ""))[:256]
        if not user.has_usable_password() or not user.check_password(current):
            errors["current"] = _("The current password is incorrect.")
        if not new1:
            errors["new1"] = _("Enter a new password")
        elif new1 != new2:
            errors["new2"] = _("Passwords do not match.")
        elif new1 == current:
            errors["new1"] = _("The new password must differ from the temporary one.")
        else:
            try:
                password_validation.validate_password(new1, user)
            except ValidationError as exc:
                errors["new1"] = " ".join(exc.messages)
        if not errors:
            from apps.audit.models import AuditLog
            from apps.audit.services import log_action

            set_personal_password(user, new1)
            update_session_auth_hash(request, user)  # boshqa qurilmalardagi sessiyalar yopiladi, bu sessiya qoladi
            log_action(AuditLog.Action.PASSWORD_CHANGE, user, actor=user)
            messages.success(request, _("Your new password is saved."))
            return redirect(panel_url(user) or reverse("accounts:profile"))
    return render(request, "accounts/password_change.html", {"errors": errors, "forced": user.must_change_password})


# ---------------------------------------------------------------- Telegram profiliga email bog'lash

@sensitive_post_parameters()
@require_POST
def link_email_view(request):
    """Telegram (Mini App) orqali ochilgan profilga email + parol: sayt va bot hisoblari bitta bo'ladi."""
    from .merge import MergeError, link_email

    from apps.core.ratelimit import hit, trusted_client_ip

    user = request.user
    if not user.is_authenticated or not user.is_customer:
        return redirect("core:home")
    if not hit(f"link-email:{trusted_client_ip(request)}", 10, 60):
        messages.error(request, _("Too many requests. Please wait a minute and try again."))
        return redirect(reverse("accounts:profile") + "#link-email")
    try:
        result = link_email(
            user,
            email=str(request.POST.get("email", "")).strip().lower()[:254],
            password=str(request.POST.get("password", ""))[:256],
            password2=str(request.POST.get("password2", ""))[:256],
        )
    except MergeError as e:
        messages.error(request, str(e))
        return redirect(reverse("accounts:profile") + "#link-email")
    if result.pk != user.pk:
        # Profillar birlashdi: endi saytdagi (email) profil bilan davom etamiz
        tg_webapp = request.session.get("tg_webapp", False)
        login(request, result, backend="apps.accounts.backends.IdentifierBackend")
        request.session["tg_webapp"] = tg_webapp
        messages.success(request, _("Accounts merged: your Telegram is now linked to %(email)s.") % {"email": result.email})
    else:
        update_session_auth_hash(request, result)
        messages.success(request, _("Email linked. You can now log in on the website with %(email)s.") % {"email": result.email})
    return redirect("accounts:profile")


# ---------------------------------------------------------------- Telegram orqali kirish (bot havolasi)

def _bot_username() -> str:
    from django.core.cache import cache

    from apps.notifications import telegram

    username = cache.get("tg:bot_username")
    if username is None:
        try:
            username = (telegram.call("getMe", {}).get("result") or {}).get("username") or ""
        except telegram.TelegramError:
            username = ""
        cache.set("tg:bot_username", username, timeout=24 * 3600 if username else 60)
    return username


@require_POST
@ratelimit("tg-link", limit=10, window=60)
def telegram_link_start_view(request):
    """Bir martalik havola: t.me/<bot>?start=login_<token> — mijoz botda raqamini ulashadi, sayt o'zi kiradi."""
    from . import telegram_link

    username = _bot_username()
    if not username:
        return errors_response({"form": _("Telegram login is temporarily unavailable. Please use your phone number.")}, status=503)
    token = telegram_link.start(request)
    return JsonResponse({"ok": True, "url": f"https://t.me/{username}?start={telegram_link.PREFIX}{token}",
                         "expiresIn": telegram_link.TTL})


@require_GET
def telegram_link_poll_view(request):
    """Sayt har 2 soniyada so'raydi: bot tomonida raqam ulashildimi — bo'lsa, shu sessiyada kirish."""
    from . import telegram_link

    user = telegram_link.consume(request)
    if user is None:
        token = request.session.get(telegram_link.SESSION_KEY)
        return JsonResponse({"ok": True, "done": False, "expired": not (token and telegram_link.is_pending(token))})
    if not user.is_active or user.is_employee:
        return errors_response({"form": _("Your account is disabled.")}, status=403)
    current = request.user
    if (current.is_authenticated and current.is_customer and current.pk != user.pk and current.telegram_id is None):
        # Saytga paroli bilan kirib turgan mijoz Telegram'ni tasdiqladi — ikkala profil uniki: Telegram profili
        # (buyurtmalar, savatcha, keshbek) sayt profiliga qo'shiladi
        from .merge import merge_into

        tg_phone = user.phone  # Telegram tasdiqlagan raqam
        user = merge_into(user, current)
        if not user.phone_verified_at and user.phone and user.phone == tg_phone:
            from django.utils import timezone

            user.phone_verified_at = timezone.now()
            user.save(update_fields=["phone_verified_at"])
    login(request, user, backend="apps.accounts.backends.IdentifierBackend")
    request.session.set_expiry(None)
    return JsonResponse({"ok": True, "done": True, "user": user_payload(user),
                         "redirect": redirect_for(request, user, request.GET.get("next"))})
