"""
Django admin (/admin/) ning PizzaShop ko'rinishi: ikonlar, yon menyu va bosh sahifadagi dashboard ma'lumotlari.
Shablonlar: templates/admin/{base_site,nav_sidebar,index}.html, uslub: static/css/admin.css, JS: static/js/admin.js
"""
from django import template
from django.urls import NoReverseMatch, reverse
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _

register = template.Library()

# Uchinchi tomon paketlarining inglizcha nomlari — shu yerda bo'lgani uchun tools/i18n.py ularni .po ga oladi,
# LOCALE_PATHS esa Django/axes tarjimalaridan ustun turadi → admin hamma joyda o'zbekcha/ruscha ko'rsatadi.
THIRD_PARTY_LABELS = (
    _("groups"),
    _("group"),
    _("Axes"),
    _("access attempts"),
    _("access attempt"),
    _("access logs"),
    _("access log"),
    _("access failures"),
    _("access failure"),
)

# Lucide uslubidagi chiziqli ikonlar (24×24, stroke) — tashqi kutubxonasiz
ICONS = {
    "dashboard": '<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>',
    "chart": '<path d="M3 3v18h18"/><path d="m7 15 4-4 3 3 5-6"/>',
    "users": '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
    "gift": '<rect x="3" y="8" width="18" height="4" rx="1"/><path d="M12 8v13M19 12v7a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-7"/><path d="M7.5 8a2.5 2.5 0 0 1 0-5C10 3 12 8 12 8s2-5 4.5-5a2.5 2.5 0 0 1 0 5"/>',
    "shield": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="m9 12 2 2 4-4"/>',
    "lock": '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    "key": '<circle cx="7.5" cy="15.5" r="5.5"/><path d="m21 2-9.6 9.6M15.5 7.5l3 3L22 7l-3-3"/>',
    "alert": '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><path d="M12 9v4M12 17h.01"/>',
    "list": '<path d="M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01"/>',
    "store": '<path d="m2 7 2-4h16l2 4"/><path d="M2 7h20v3a3 3 0 0 1-5 2 3 3 0 0 1-5 0 3 3 0 0 1-5 0 3 3 0 0 1-5-2z"/><path d="M4 12v9h16v-9M9 21v-6h6v6"/>',
    "pin": '<path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0z"/><circle cx="12" cy="10" r="3"/>',
    "folder": '<path d="M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.7-.9l-.8-1.2A2 2 0 0 0 7.9 3H4a2 2 0 0 0-2 2v13c0 1.1.9 2 2 2z"/>',
    "pizza": '<path d="M15 11h.01M11 15h.01M16 16h.01"/><path d="m2 16 20 6-6-20A20 20 0 0 0 2 16"/><path d="M5.71 17.11a17 17 0 0 1 11.4-11.4"/>',
    "leaf": '<path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.48 19 2c1 2 2 4.18 2 8 0 5.5-4.78 10-10 10z"/><path d="M2 21c0-3 1.85-5.36 5.08-6C9.5 14.52 12 13 13 12"/>',
    "box": '<path d="M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><path d="m3.3 7 8.7 5 8.7-5M12 22V12"/>',
    "ban": '<circle cx="12" cy="12" r="10"/><path d="m4.9 4.9 14.2 14.2"/>',
    "star": '<path d="m12 2 3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01z"/>',
    "heart": '<path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7z"/>',
    "tag": '<path d="M12.6 2.6A2 2 0 0 0 11.2 2H4a2 2 0 0 0-2 2v7.2a2 2 0 0 0 .6 1.4l8.7 8.7a2.4 2.4 0 0 0 3.4 0l6.6-6.6a2.4 2.4 0 0 0 0-3.4z"/><circle cx="7.5" cy="7.5" r=".5" fill="currentColor"/>',
    "settings": '<path d="M12.22 2h-.44a2 2 0 0 0-2 2v.18a2 2 0 0 1-1 1.73l-.43.25a2 2 0 0 1-2 0l-.15-.08a2 2 0 0 0-2.73.73l-.22.38a2 2 0 0 0 .73 2.73l.15.1a2 2 0 0 1 1 1.72v.51a2 2 0 0 1-1 1.74l-.15.09a2 2 0 0 0-.73 2.73l.22.38a2 2 0 0 0 2.73.73l.15-.08a2 2 0 0 1 2 0l.43.25a2 2 0 0 1 1 1.73V20a2 2 0 0 0 2 2h.44a2 2 0 0 0 2-2v-.18a2 2 0 0 1 1-1.73l.43-.25a2 2 0 0 1 2 0l.15.08a2 2 0 0 0 2.73-.73l.22-.39a2 2 0 0 0-.73-2.73l-.15-.08a2 2 0 0 1-1-1.74v-.5a2 2 0 0 1 1-1.74l.15-.09a2 2 0 0 0 .73-2.73l-.22-.38a2 2 0 0 0-2.73-.73l-.15.08a2 2 0 0 1-2 0l-.43-.25a2 2 0 0 1-1-1.73V4a2 2 0 0 0-2-2z"/><circle cx="12" cy="12" r="3"/>',
    "calendar": '<rect x="3" y="4" width="18" height="18" rx="2"/><path d="M16 2v4M8 2v4M3 10h18"/>',
    "inbox": '<path d="M22 12h-6l-2 3h-4l-2-3H2"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>',
    "file": '<path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7z"/><path d="M14 2v4a2 2 0 0 0 2 2h4M16 13H8M16 17H8M10 9H8"/>',
    "bag": '<path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z"/><path d="M3 6h18M16 10a4 4 0 0 1-8 0"/>',
    "ticket": '<path d="M2 9a3 3 0 0 1 0 6v2a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-2a3 3 0 0 1 0-6V7a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2z"/><path d="M13 5v2M13 17v2M13 11v2"/>',
    "truck": '<path d="M14 18V6a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2v11a1 1 0 0 0 1 1h2M15 18H9M19 18h2a1 1 0 0 0 1-1v-3.65a1 1 0 0 0-.22-.62l-3.48-4.35A1 1 0 0 0 17.52 8H14"/><circle cx="17" cy="18" r="2"/><circle cx="7" cy="18" r="2"/>',
    "clock": '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
    "cart": '<circle cx="8" cy="21" r="1"/><circle cx="19" cy="21" r="1"/><path d="M2.05 2.05h2l2.66 12.42a2 2 0 0 0 2 1.58h9.78a2 2 0 0 0 1.95-1.57l1.65-7.43H5.12"/>',
    "send": '<path d="m22 2-7 20-4-9-9-4z"/><path d="M22 2 11 13"/>',
    "map": '<path d="M14.1 6 9.9 4 3 7v13l6.9-3 4.2 2L21 16V3z"/><path d="M9.9 4v13M14.1 6v13"/>',
    "thumb": '<path d="M7 10v12M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88"/>',
    "card": '<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M2 10h20"/>',
    "chef": '<path d="M17 21a1 1 0 0 0 1-1v-5.35c0-.46.32-.85.74-1.03A4 4 0 0 0 16.5 6a5 5 0 0 0-9 0 4 4 0 0 0-2.24 7.62c.42.18.74.57.74 1.03V20a1 1 0 0 0 1 1z"/><path d="M6 17h12"/>',
    "wallet": '<path d="M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2a1 1 0 0 0-1-1"/><path d="M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4"/>',
    "board": '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M9 3v18M15 3v18"/>',
    "external": '<path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
    "logout": '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>',
    "moon": '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9z"/>',
    "menu": '<path d="M4 6h16M4 12h16M4 18h16"/>',
    "x": '<path d="M18 6 6 18M6 6l12 12"/>',
    "search": '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "chevron": '<path d="m9 18 6-6-6-6"/>',
    "up": '<path d="m18 15-6-6-6 6"/>',
    "down": '<path d="m6 9 6 6 6-6"/>',
    "password": '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 9.9-1"/>',
    "dot": '<circle cx="12" cy="12" r="3" fill="currentColor"/>',
}

MODEL_ICONS = {
    "accounts.user": "users", "accounts.bonustransaction": "gift",
    "audit.auditlog": "shield",
    "auth.group": "lock",
    "axes.accessattempt": "key", "axes.accesslog": "list", "axes.accessfailurelog": "alert",
    "branches.branch": "store", "branches.courierlocation": "pin",
    "catalog.category": "folder", "catalog.product": "pizza", "catalog.ingredient": "leaf",
    "catalog.ingredientstock": "box", "catalog.branchproductstop": "ban", "catalog.productreview": "star",
    "catalog.favorite": "heart", "catalog.tag": "tag",
    "core.sitesettings": "settings", "core.event": "calendar", "core.eventrequest": "inbox", "core.legalpage": "file",
    "orders.order": "bag", "orders.promocode": "ticket", "orders.deliverytariff": "truck", "orders.happyhour": "clock",
    "orders.abandonedcart": "cart", "orders.promobroadcast": "send", "orders.deliveryzone": "map",
    "orders.orderrating": "thumb",
    "payments.payment": "card",
}

APP_ICONS = {
    "accounts": "users", "audit": "shield", "auth": "lock", "axes": "key", "branches": "store", "catalog": "pizza",
    "core": "settings", "orders": "bag", "payments": "card",
}


def svg(name: str, cls: str = "pz-icon") -> str:
    return (
        f'<svg class="{cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
        f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICONS.get(name, ICONS["dot"])}</svg>'
    )


@register.simple_tag
def pz_icon(name, cls="pz-icon"):
    return mark_safe(svg(name, cls))  # noqa: S308 — faqat yuqoridagi doimiy ICONS


@register.simple_tag
def pz_model_icon(app_label, object_name, cls="pz-icon"):
    key = f"{app_label}.{str(object_name).lower()}"
    return mark_safe(svg(MODEL_ICONS.get(key) or APP_ICONS.get(app_label, "dot"), cls))  # noqa: S308


@register.simple_tag
def pz_app_icon(app_label, cls="pz-icon"):
    return mark_safe(svg(APP_ICONS.get(app_label, "folder"), cls))  # noqa: S308


def _url(name, *args):
    try:
        return reverse(name, args=args)
    except NoReverseMatch:
        return ""


# Yon menyudagi o'zimizning sahifalar (oldingi /dashboard/admin/ gorizontal menyusidagi barcha bo'limlar).
# Matnlar eski menyu bilan bir xil msgid — tarjimalari tayyor.
PANEL_GROUPS = (
    (_("Work panels"), (
        ("dashboard:admin_analytics", "chart", _("Analytics")),
        ("dashboard:orders", "board", _("Orders board")),
        ("dashboard:promotions", "gift", _("Promotions")),
        ("dashboard:kitchen", "chef", _("Kitchen screen")),
        ("dashboard:inventory", "box", _("Inventory")),
        ("dashboard:live_map", "map", _("Live map")),
        ("dashboard:couriers", "truck", _("Couriers")),
        ("dashboard:admin_staff", "users", _("Staff")),
        ("dashboard:finance", "wallet", _("Finance")),
    )),
    (_("Management"), (
        ("dashboard:branches", "store", _("Branches")),
        ("dashboard:audit", "shield", _("Audit Log")),
        ("dashboard:admin_products", "pizza", _("Menu & prices")),
        ("dashboard:admin_zones", "pin", _("Delivery zones")),
        ("dashboard:admin_customers", "heart", _("Top-100 customers")),
        ("dashboard:admin_reviews", "star", _("Reviews")),
    )),
)


@register.simple_tag(takes_context=True)
def pz_panels(context):
    """[{"label", "items": [{"url", "icon", "label", "active"}]}] — joriy sahifa ajratib ko'rsatiladi."""
    request = context.get("request")
    path = request.path if request else ""
    groups = []
    for title, items in PANEL_GROUPS:
        links = []
        for name, icon, label in items:
            if url := _url(name):
                links.append({"url": url, "icon": icon, "label": label, "active": path.startswith(url)})
        if links:
            groups.append({"label": title, "items": links})
    return groups


STATUS_TONE = {
    "pending_payment": "amber", "accepted": "sky", "cooking": "orange", "ready": "violet",
    "on_the_way": "blue", "delivered": "green", "cancelled": "red",
}


@register.simple_tag
def pz_dashboard():
    """Bosh sahifa (admin index) uchun: KPI, 14 kunlik grafik, so'nggi buyurtmalar, top taomlar."""
    from apps.dashboard.admin_views import analytics_data
    from apps.orders.models import Order

    data = analytics_data()
    kpi = data["kpi"]
    yesterday = kpi["revenueYesterday"]
    change = round((kpi["revenueToday"] - yesterday) / yesterday * 100) if yesterday else None

    recent = []
    for o in Order.objects.select_related("user", "branch").order_by("-created_at")[:8]:
        recent.append({
            "id": o.pk,
            "url": _url("admin:orders_order_change", o.pk),
            "customer": o.customer_name or (o.user.display_name if o.user_id else "") or o.phone or "—",
            "branch": o.branch.name if o.branch_id else "",
            "total": o.total,
            "status": o.get_status_display(),
            "tone": STATUS_TONE.get(o.status, "gray"),
            "created": o.created_at,
        })

    top = data["topProducts"]
    top_max = max(top["qty"], default=0) or 1
    return {
        "kpi": kpi,
        "change": change,
        "chart": {"labels": data["days"]["labels"], "revenue": data["days"]["revenue"], "orders": data["days"]["orders"]},
        "recent": recent,
        "top": [
            {"name": n, "qty": q, "pct": round(q / top_max * 100)}
            for n, q in zip(top["labels"][:6], top["qty"][:6])
        ],
        "status_today": data["statusToday"],
        "orders_url": _url("admin:orders_order_changelist"),
    }


@register.simple_tag
def pz_quick_actions():
    """Bosh sahifadagi tezkor tugmalar: eng ko'p ishlatiladigan "qo'shish" sahifalari."""
    items = [
        ("admin:catalog_product_add", "pizza", _("New dish")),
        ("admin:orders_promocode_add", "ticket", _("New promo code")),
        ("admin:core_event_add", "calendar", _("New event")),
        ("admin:branches_branch_add", "store", _("New branch")),
    ]
    out = [{"url": u, "icon": i, "label": label} for name, i, label in items if (u := _url(name))]
    settings_url = _url("admin:core_sitesettings_changelist")
    if settings_url:
        out.append({"url": settings_url, "icon": "settings", "label": _("Site settings")})
    return out


@register.filter
def initials(user):
    name = (getattr(user, "get_full_name", lambda: "")() or user.get_username() or "?").strip()
    parts = name.split()
    return ((parts[0][:1] + (parts[1][:1] if len(parts) > 1 else "")) or "?").upper()


@register.simple_tag
def pz_badge(text, tone):
    return format_html('<span class="pz-badge pz-badge--{}">{}</span>', tone, text)
