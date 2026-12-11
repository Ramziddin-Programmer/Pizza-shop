"""
Menejer paneli (/dashboard/manager/): chap menyuli bosh sahifa — FAQAT o'z filialining statistikasi
(bugungi tushum, buyurtmalar, o'rtacha chek, 14 kunlik grafik, so'nggi buyurtmalar, top taomlar)
va "Menyu va narxlar" — filial stop-listini qo'lda boshqarish.

Super Admin ham ochishi mumkin (?branch= bilan tanlangan filial, tanlanmasa — hammasi).
Ichki bo'limlar (buyurtmalar, kuryerlar, moliya...) o'z sahifalarida; ularning tepasida "← Bosh panelga".
"""
from datetime import timedelta
from decimal import Decimal

from django.contrib import messages
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Prefetch, Sum
from django.db.models.functions import TruncDate
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.generic import TemplateView

from apps.accounts.permissions import RoleRequiredMixin
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.branches.models import Branch
from apps.branches.scope import branch_for, scope_orders
from apps.catalog.models import BranchProductStop, Category, Product, ProductSize
from apps.orders.models import Order, OrderItem

from .admin_views import _day_start
from .staff_views import MANAGER_ROLES

# Menejerning chap menyusi. Filiallar, Audit jurnali va tizim sozlamalari — faqat Super Admin'da (/admin/).
MANAGER_MENU = (
    ("dashboard:manager_home", "dashboard", gettext_lazy("Dashboard")),
    ("dashboard:orders", "board", gettext_lazy("Orders board")),
    ("dashboard:promotions", "gift", gettext_lazy("Promotions")),
    ("dashboard:kitchen", "chef", gettext_lazy("Kitchen screen")),
    ("dashboard:inventory", "box", gettext_lazy("Inventory")),
    ("dashboard:live_map", "map", gettext_lazy("Live map")),
    ("dashboard:couriers", "truck", gettext_lazy("Couriers")),
    ("dashboard:staff", "users", gettext_lazy("Staff")),
    ("dashboard:finance", "wallet", gettext_lazy("Finance")),
    ("dashboard:branch_menu", "pizza", gettext_lazy("Menu & prices")),
)

ACTIVE_STATUSES = (Order.Status.ACCEPTED, Order.Status.COOKING, Order.Status.READY, Order.Status.ON_THE_WAY)

# Holat belgisi ranglari (Tailwind; light mode'dagi moslari static/src/input.css da)
STATUS_BADGE = {
    Order.Status.PENDING_PAYMENT: "bg-amber-400/15 text-amber-300",
    Order.Status.ACCEPTED: "bg-sky-400/15 text-sky-300",
    Order.Status.COOKING: "bg-orange-400/15 text-orange-300",
    Order.Status.READY: "bg-violet-400/15 text-violet-300",
    Order.Status.ON_THE_WAY: "bg-blue-400/15 text-blue-300",
    Order.Status.DELIVERED: "bg-emerald-400/15 text-emerald-300",
    Order.Status.CANCELLED: "bg-red-400/15 text-red-300",
}


def manager_menu(request, current: str) -> list[dict]:
    return [
        {"url": reverse(name), "icon": icon, "label": label, "active": name == current}
        for name, icon, label in MANAGER_MENU
    ]


def branch_dashboard(request, branch: Branch | None) -> dict:
    """Bosh sahifa ma'lumotlari — scope_orders orqali: menejer faqat o'z filialini ko'radi."""
    today = timezone.localdate()
    orders = scope_orders(Order.objects.all(), request, branch)
    valid = orders.exclude(status=Order.Status.CANCELLED)
    today_qs = valid.filter(created_at__gte=_day_start(today))

    agg = today_qs.aggregate(s=Sum("total"), n=Count("id"))
    revenue, count = agg["s"] or Decimal(0), agg["n"]
    yesterday = valid.filter(
        created_at__gte=_day_start(today - timedelta(days=1)), created_at__lt=_day_start(today)
    ).aggregate(s=Sum("total"))["s"] or Decimal(0)

    start = today - timedelta(days=13)
    by_day = {
        row["day"]: row
        for row in valid.filter(created_at__gte=_day_start(start))
        .annotate(day=TruncDate("created_at")).values("day")
        .annotate(revenue=Sum("total"), count=Count("id"))
    }
    days = [start + timedelta(days=i) for i in range(14)]

    line_total = ExpressionWrapper((F("base_price") + F("extras_price")) * F("quantity"), output_field=DecimalField())
    top = list(
        OrderItem.objects.filter(order__in=valid.filter(created_at__gte=_day_start(today - timedelta(days=29))), is_gift=False)
        .values("product_name").annotate(qty=Sum("quantity"), revenue=Sum(line_total)).order_by("-qty")[:5]
    )
    top_max = max((p["qty"] for p in top), default=0) or 1

    recent = [
        {
            "id": o.pk, "customer": o.customer_name or o.phone or "—", "total": o.total, "created": o.created_at,
            "status": o.get_status_display(), "badge": STATUS_BADGE.get(o.status, "bg-white/10 text-white/70"),
            "payment": o.get_payment_method_display(),
        }
        for o in orders.order_by("-created_at")[:8]
    ]

    return {
        "kpi": {
            "revenue": revenue,
            "orders": count,
            "avg": (revenue / count) if count else Decimal(0),
            "active": valid.filter(status__in=ACTIVE_STATUSES).count(),
            "awaiting": orders.filter(status=Order.Status.PENDING_PAYMENT).count(),
            "change": round((revenue - yesterday) / yesterday * 100) if yesterday else None,
            "yesterday": yesterday,
        },
        "chart": {
            "labels": [d.strftime("%d.%m") for d in days],
            "revenue": [float(by_day[d]["revenue"] or 0) if d in by_day else 0 for d in days],
            "orders": [by_day[d]["count"] if d in by_day else 0 for d in days],
        },
        "top": [{**p, "pct": round(p["qty"] / top_max * 100)} for p in top],
        "recent": recent,
    }


class ManagerHomeView(RoleRequiredMixin, TemplateView):
    """/dashboard/manager/ — menejerning bosh sahifasi (chap menyu + filial statistikasi)."""

    allowed_roles = MANAGER_ROLES
    template_name = "dashboard/manager_home.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        branch = branch_for(self.request)
        ctx.update(
            panel="manager_dashboard",
            role_label=user.get_role_display(),
            branch=branch,
            branches=Branch.objects.all() if user.is_super_admin else None,
            all_label=_("All branches") if user.is_super_admin else None,
            menu=manager_menu(self.request, "dashboard:manager_home"),
            d=branch_dashboard(self.request, branch) if (branch or user.is_super_admin) else None,
        )
        return ctx


class BranchMenuView(RoleRequiredMixin, TemplateView):
    """
    /dashboard/manager/menu/ — "Menyu va narxlar": filial menyusi va stop-list.
    Narxlar butun tarmoq uchun bitta (Super Admin o'zgartiradi) — bu yerda faqat ko'rsatiladi.
    Menejer o'z filialida taomni qo'lda to'xtatadi / qaytaradi; masalliq tugagani uchun avtomatik to'xtaganlari
    ombor kirimi bilan qaytadi (Ombor bo'limi).
    """

    allowed_roles = MANAGER_ROLES
    template_name = "dashboard/branch_menu.html"

    def _branch(self):
        branch = branch_for(self.request)
        if branch is None and self.request.user.is_super_admin:
            branch = Branch.objects.order_by("pk").first()  # stop-list doim bitta filial bo'yicha
        return branch

    def _redirect(self, branch):
        url = reverse("dashboard:branch_menu")
        return redirect(f"{url}?branch={branch.pk}" if branch is not None and self.request.user.is_super_admin else url)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        branch = self._branch()
        stops = {s.product_id: s for s in BranchProductStop.objects.filter(branch=branch)} if branch else {}
        products_qs = (
            Product.objects.filter(is_active=True)
            .prefetch_related(Prefetch("sizes", queryset=ProductSize.objects.order_by("price")))
            .order_by("sort_order", "name")
        )
        categories = list(
            Category.objects.filter(is_active=True).order_by("sort_order", "name")
            .prefetch_related(Prefetch("products", queryset=products_qs))
        )
        counts = {"total": 0, "stopped": 0}
        for c in categories:
            for p in c.products.all():
                stop = stops.get(p.pk)
                sizes = list(p.sizes.all())
                p.min_price = sizes[0].price if sizes else None
                p.size_count = len(sizes)
                # network — Super Admin butun tarmoqda to'xtatgan; manual / auto — shu filialda
                p.state = "network" if not p.is_available else ("manual" if stop and stop.manual else "auto" if stop else "ok")
                counts["total"] += 1
                counts["stopped"] += p.state != "ok"
        ctx.update(
            panel="branch_menu",
            branch=branch,
            branches=Branch.objects.all() if self.request.user.is_super_admin else None,
            all_label=None,
            categories=[c for c in categories if c.products.all()],
            counts=counts,
        )
        return ctx

    def post(self, request, *args, **kwargs):
        branch = self._branch()
        if branch is None:
            messages.error(request, _("You are not assigned to a branch yet — ask the Super Admin."))
            return redirect("dashboard:branch_menu")
        try:
            product = get_object_or_404(Product, pk=int(request.POST.get("id", "")), is_active=True)
        except ValueError:
            messages.error(request, _("Dish not found."))
            return self._redirect(branch)
        action = request.POST.get("action")
        stop = BranchProductStop.objects.filter(branch=branch, product=product).first()
        if action == "stop":
            if stop is None:
                BranchProductStop.objects.create(branch=branch, product=product, manual=True)
            elif not stop.manual:
                stop.manual = True
                stop.save(update_fields=["manual"])
            log_action(AuditLog.Action.STOP_LIST, product, changes={"stop_list": [False, True]}, note=branch.name, request=request)
            messages.success(request, _("“%(name)s” is on the stop-list in this branch.") % {"name": product.name})
        elif action == "resume":
            if stop is not None and not stop.manual:
                messages.error(request, _("“%(name)s” is stopped because ingredients ran out — restock them in Inventory.") % {"name": product.name})
                return self._redirect(branch)
            if stop is not None:
                stop.delete()
                log_action(AuditLog.Action.STOP_LIST, product, changes={"stop_list": [True, False]}, note=branch.name, request=request)
            messages.success(request, _("“%(name)s” is back on the menu in this branch.") % {"name": product.name})
        return self._redirect(branch)
