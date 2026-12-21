"""
"Mijoz kirishi" (kirish modalining chap tabi) — 3 bosqichli SMS oqimi:

  POST /auth/phone/start/   {phone}                         → SMS kod; javobda mode: "login" | "register"
  POST /auth/phone/verify/  {phone, code[, name, gender, birthDate]} → kirish yoki ro'yxatdan o'tish

Kabinetda "Telefon raqamni o'zgartirish":
  POST /profile/phone/send/   {phone}        → yangi raqamga SMS kod
  POST /profile/phone/verify/ {phone, code}  → raqam almashtiriladi

Frontend: templates/partials/auth_modal.html, static/js/app.js (authModal), templates/accounts/profile.html.
"""
from datetime import date

from django.contrib.auth import login
from django.http import JsonResponse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.core.ratelimit import client_ip, ratelimit

from . import otp, phone_auth
from .backends import normalize_phone
from .roles import redirect_for
from .views import customer_alt_auth, errors_response, read_json, start_session, user_payload

PHONE_ERROR = "Use the format +998 90 123 45 67"
SESSION_KEY = "phone_auth"


def _send(request, phone: str, extra: dict) -> JsonResponse:
    result = otp.send_code(phone, client_ip(request))
    if not result["ok"]:
        return JsonResponse({"ok": False, "errors": {"form": result["error"]}, "resendIn": result.get("resendIn"),
                             "limit": bool(result.get("limit"))}, status=429)
    data = {"ok": True, "phone": phone, "resendIn": result["resendIn"], **extra}
    if "debugCode" in result:
        data["debugCode"] = result["debugCode"]
    return JsonResponse(data)


@customer_alt_auth
@require_POST
@ratelimit("phone-start", limit=10, window=60)
def phone_start_view(request):
    phone = normalize_phone(str(read_json(request).get("phone") or ""))
    if not phone:
        return errors_response({"phone": _(PHONE_ERROR)})
    # Raqam xodimga tegishli bo'lsa ham — oddiy mijoz sifatida kiradi (alohida mijoz profili ochiladi / topiladi)
    status = phone_auth.phone_status(phone)
    request.session[SESSION_KEY] = {"phone": phone, "mode": status["mode"]}
    return _send(request, phone, {"mode": status["mode"], "recycled": status["recycled"]})


def _parse_birth_date(value: str):
    try:
        d = date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None
    today = date.today()
    return d if date(today.year - 110, 1, 1) <= d <= today else None


@customer_alt_auth
@require_POST
@ratelimit("phone-verify", limit=20, window=60)
def phone_verify_view(request):
    data = read_json(request)
    phone = normalize_phone(str(data.get("phone") or ""))
    pending = request.session.get(SESSION_KEY) or {}
    if not phone or pending.get("phone") != phone:
        return errors_response({"form": _("Request a new code.")})

    errors = {}
    if pending.get("mode") == "register":
        name = str(data.get("name", "")).strip()[:150]
        gender = str(data.get("gender", ""))
        birth = _parse_birth_date(data.get("birthDate"))
        if len(name) < 2:
            errors["name"] = _("Enter your name")
        if gender not in ("male", "female"):
            errors["gender"] = _("Choose your gender")
        if birth is None:
            errors["birthDate"] = _("Enter your date of birth")
    if errors:
        return errors_response(errors)

    error = otp.check_code(phone, data.get("code"))
    if error:
        return errors_response({"code": error})

    if pending.get("mode") == "register":
        try:
            user = phone_auth.register_customer(phone, name=name, gender=gender, birth_date=birth)
        except ValueError:
            return errors_response({"phone": _("This phone number is already registered.")})
        status = 201
    else:
        user = phone_auth.find_owner(phone)
        if user is None:
            return errors_response({"form": _("Request a new code.")})
        if not user.is_active:
            return errors_response({"form": _("Your account is disabled.")}, status=403)
        if not user.phone_verified_at:
            user.phone_verified_at = timezone.now()
            user.save(update_fields=["phone_verified_at"])
        status = 200

    request.session.pop(SESSION_KEY, None)
    login(request, user, backend="apps.accounts.backends.IdentifierBackend")
    start_session(request, user, remember=True)
    otp.mark_verified(request, phone)
    return JsonResponse({"ok": True, "user": user_payload(user), "redirect": redirect_for(request, user, data.get("next"))},
                        status=status)


# ---------------------------------------------------------------- Kabinet: telefon raqamni o'zgartirish

def _customer_or_403(request):
    user = request.user
    if not user.is_authenticated or not user.is_customer:
        return None
    return user


@customer_alt_auth
@require_POST
@ratelimit("phone-change", limit=10, window=60)
def phone_change_send_view(request):
    user = _customer_or_403(request)
    if user is None:
        return errors_response({"form": _("Log in first.")}, status=403)
    phone = normalize_phone(str(read_json(request).get("phone") or ""))
    if not phone:
        return errors_response({"phone": _(PHONE_ERROR)})
    if phone == user.phone:
        return errors_response({"phone": _("This is already your phone number.")})
    owner = phone_auth.find_owner(phone)
    if owner is not None and not phone_auth.is_stale(owner):
        return errors_response({"phone": _("This phone number is already registered.")})
    request.session["phone_change"] = phone
    return _send(request, phone, {})


@customer_alt_auth
@require_POST
@ratelimit("phone-change-verify", limit=20, window=60)
def phone_change_verify_view(request):
    user = _customer_or_403(request)
    if user is None:
        return errors_response({"form": _("Log in first.")}, status=403)
    data = read_json(request)
    phone = normalize_phone(str(data.get("phone") or ""))
    if not phone or request.session.get("phone_change") != phone:
        return errors_response({"form": _("Request a new code.")})
    error = otp.check_code(phone, data.get("code"))
    if error:
        return errors_response({"code": error})
    try:
        phone_auth.change_phone(user, phone)
    except ValueError:
        return errors_response({"phone": _("This phone number is already registered.")})
    request.session.pop("phone_change", None)
    otp.mark_verified(request, phone)
    return JsonResponse({"ok": True, "phone": phone, "user": user_payload(user)})
