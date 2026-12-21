"""Telefonni SMS kod bilan tasdiqlash: savatchadagi "Kod yuborish" / "Tasdiqlash" (static/js/app.js → checkout.otp)."""
from django.http import JsonResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from apps.core.ratelimit import client_ip, ratelimit

from . import otp
from .backends import normalize_phone
from .views import customer_alt_auth, read_json

PHONE_ERROR = "Use the format +998 90 123 45 67"


@customer_alt_auth
@require_POST
@ratelimit("otp-send", limit=5, window=60)
def otp_send_view(request):
    phone = normalize_phone(read_json(request).get("phone") or "")
    if not phone:
        return JsonResponse({"ok": False, "errors": {"phone": _(PHONE_ERROR)}}, status=400)
    if otp.is_verified(request, phone):
        return JsonResponse({"ok": True, "verified": True})
    result = otp.send_code(phone, client_ip(request))
    if not result["ok"]:
        return JsonResponse({"ok": False, "errors": {"otp": result["error"]}, "resendIn": result.get("resendIn")}, status=429)
    data = {"ok": True, "resendIn": result["resendIn"], "message": _("We sent a code to %(phone)s") % {"phone": phone}}
    if "debugCode" in result:
        data["debugCode"] = result["debugCode"]
    return JsonResponse(data)


@customer_alt_auth
@require_POST
@ratelimit("otp-verify", limit=20, window=60)
def otp_verify_view(request):
    data = read_json(request)
    phone = normalize_phone(data.get("phone") or "")
    if not phone:
        return JsonResponse({"ok": False, "errors": {"phone": _(PHONE_ERROR)}}, status=400)
    error = otp.check_code(phone, data.get("code"))
    if error:
        return JsonResponse({"ok": False, "errors": {"otp": error}}, status=400)
    otp.mark_verified(request, phone)
    return JsonResponse({"ok": True, "verified": True, "phone": phone})
