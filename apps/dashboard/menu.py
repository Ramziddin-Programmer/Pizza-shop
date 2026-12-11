"""
Xodimlar panelining YAGONA menyusi — rolga qarab bandlar chiqadi.

Bir manbadan foydalanadi:
  - panel qobig'i (templates/dashboard/panel_base.html) — chap menyu, apps/dashboard/templatetags/panel_tags.py;
  - Django admin yon menyusi (Super Admin) — apps/core/templatetags/admin_theme.py → PANEL_GROUPS.
Yangi bo'lim qo'shish — shu yerga bitta qator.
"""
from django.urls import NoReverseMatch, reverse
from django.utils.translation import gettext_lazy as _

from apps.accounts.models import User

R = User.Role
S, M = R.SUPER_ADMIN, R.MANAGER

# Rolning bosh sahifasi (chap menyuning birinchi bandi — "Bosh panel")
HOME = {
    S: "admin:index",
    M: "dashboard:manager_home",
    R.COOK: "dashboard:cook_home",
    R.COOK_ASSISTANT: "dashboard:cook_home",
    R.WAITER: "dashboard:staff_home",
    R.OTHER: "dashboard:staff_home",
}

# (url nomi — yoki {rol: url nomi}, ikon, matn, qaysi rollar ko'radi)
GROUPS = (
    (_("Work panels"), (
        ("dashboard:admin_analytics", "chart", _("Analytics"), (S,)),
        ("dashboard:orders", "board", _("Orders board"), (S, M)),
        ("dashboard:promotions", "gift", _("Promotions"), (S, M)),
        ("dashboard:kitchen", "chef", _("Kitchen screen"), (S, M)),
        ("dashboard:inventory", "box", _("Inventory"), (S, M)),
        ("dashboard:live_map", "map", _("Live map"), (S, M)),
        ("dashboard:couriers", "truck", _("Couriers"), (S, M)),
        ({S: "dashboard:admin_staff", M: "dashboard:staff"}, "users", _("Staff"), (S, M)),
        ("dashboard:finance", "wallet", _("Finance"), (S, M)),
        ("dashboard:branch_menu", "pizza", _("Menu & prices"), (M,)),
    )),
    (_("Management"), (
        ("dashboard:branches", "store", _("Branches"), (S,)),
        ("dashboard:audit", "shield", _("Audit Log"), (S,)),
        ("dashboard:admin_products", "pizza", _("Menu & prices"), (S,)),
        ("dashboard:branch_menu", "ban", _("Stop-list"), (S,)),
        ("dashboard:admin_zones", "pin", _("Delivery zones"), (S,)),
        ("dashboard:admin_customers", "heart", _("Top-100 customers"), (S,)),
        ("dashboard:admin_reviews", "star", _("Reviews"), (S,)),
    )),
)

BADGE = {S: "Admin", M: "Manager"}


def _resolve(name, role):
    name = name.get(role) if isinstance(name, dict) else name
    if not name:
        return ""
    try:
        return reverse(name)
    except NoReverseMatch:
        return ""


def items_for(role) -> list[tuple]:
    """[(guruh matni, [(url nomi, ikon, matn), ...]), ...] — rol ko'radigan bandlar (bosh sahifasiz)."""
    out = []
    for title, items in GROUPS:
        rows = [
            (name.get(role) if isinstance(name, dict) else name, icon, label)
            for name, icon, label, roles in items if role in roles
        ]
        if rows:
            out.append((title, rows))
    return out


def menu_for(user, path: str) -> dict:
    """Chap menyu: bosh sahifa + guruhlar; joriy sahifa — eng uzun mos keluvchi manzil (masalan /dashboard/manager/map/)."""
    role = user.role
    home_url = _resolve(HOME.get(role, ""), role)
    groups = []
    for title, items in GROUPS:
        links = []
        for name, icon, label, roles in items:
            if role in roles and (url := _resolve(name, role)):
                links.append({"url": url, "icon": icon, "label": label, "active": False})
        if links:
            groups.append({"label": title, "items": links})
    home = {"url": home_url, "icon": "dashboard", "label": _("Dashboard"), "active": False} if home_url else None

    candidates = ([home] if home else []) + [i for g in groups for i in g["items"]]
    best = max((i for i in candidates if i["url"] and path.startswith(i["url"])), key=lambda i: len(i["url"]), default=None)
    if best is not None:
        best["active"] = True
    return {"home": home, "groups": groups, "badge": BADGE.get(role, "Team"), "current": best}
