"""Rolga qarab yo'naltirish (Smart Redirect)."""
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from .models import User


PANEL_URL_NAMES = {
    User.Role.SUPER_ADMIN: "admin:index",  # /admin/ — chap menyuli boshqaruv paneli
    User.Role.MANAGER: "dashboard:manager_home",  # /dashboard/manager/
    User.Role.COURIER: "dashboard:courier_home",  # /dashboard/courier/
    User.Role.COOK: "dashboard:cook_home",  # /dashboard/cook/
    User.Role.COOK_ASSISTANT: "dashboard:cook_home",
    User.Role.WAITER: "dashboard:staff_home",  # /dashboard/staff/
    User.Role.OTHER: "dashboard:staff_home",
}


def panel_url(user) -> str | None:
    """Rolning bosh sahifasi. Mijoz uchun None — u turgan sahifasida (asosiy saytda) qoladi."""
    name = PANEL_URL_NAMES.get(user.role)
    return reverse(name) if name else None


def safe_next(request, next_url: str | None) -> str | None:
    if next_url and url_has_allowed_host_and_scheme(
        next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return next_url
    return None


def redirect_for(request, user, next_url=None) -> str | None:
    """
    Kirgandan keyin qayerga borish kerak:
    1) xavfsiz ?next= bo'lsa — o'sha sahifa (ruxsat u yerning o'zida tekshiriladi);
    2) aks holda rolning paneli; mijoz — turgan sahifasida qoladi (None).
    """
    return safe_next(request, next_url) or panel_url(user)
