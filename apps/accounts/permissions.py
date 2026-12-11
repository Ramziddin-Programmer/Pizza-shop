"""
Rolga asoslangan ruxsatlar (RBAC). Tugmani yashirish yetarli emas — har bir view shu yerda tekshiradi.

    class OrdersBoard(RoleRequiredMixin, TemplateView):
        allowed_roles = (User.Role.MANAGER, User.Role.SUPER_ADMIN)

    @role_required(User.Role.COURIER)
    def my_deliveries(request): ...
"""
from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.urls import reverse


def login_url():
    # Alohida login sahifasi yo'q: joriy tildagi bosh sahifada modal ochiladi
    return reverse("core:home") + "#login"


def check_role(request, allowed_roles):
    """None — ruxsat bor; aks holda javob (login'ga yo'naltirish) yoki PermissionDenied."""
    user = request.user
    if not user.is_authenticated:
        return redirect_to_login(request.get_full_path(), login_url())
    if allowed_roles and user.role not in allowed_roles:
        raise PermissionDenied
    return None


class RoleRequiredMixin:
    allowed_roles: tuple = ()  # bo'sh — istalgan kirgan foydalanuvchi

    def dispatch(self, request, *args, **kwargs):
        denied = check_role(request, self.allowed_roles)
        if denied is not None:
            return denied
        return super().dispatch(request, *args, **kwargs)


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            denied = check_role(request, roles)
            return denied if denied is not None else view(request, *args, **kwargs)

        return wrapper

    return decorator
