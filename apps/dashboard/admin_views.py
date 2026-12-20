"""
Super Admin paneli:
  - Analitika (Chart.js): bugungi tushum, buyurtmalar, 14 kunlik grafik, eng ko'p sotilganlar, kuryerlar tezligi;
  - Yetkazish zonalari (xaritada chiziladi) va bepul yetkazish chegarasi;
  - Top-100 mijozlar va ularga Telegram xabari;
  - Xodimlar (Menejer, Kuryer, Oshpaz) — yaratish, bloklash, o'chirish, parolni almashtirish;
  - Taomlar narxi, rasmi, mavjudligi;
  - Sharhlarni tasdiqlash.
"""
import io
import json
import uuid
from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db.models import Count, DecimalField, ExpressionWrapper, F, Sum
from django.db.models.functions import ExtractHour, TruncDate
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.generic import TemplateView
from PIL import Image, ImageOps, UnidentifiedImageError

from apps.accounts.models import User
from apps.accounts.permissions import RoleRequiredMixin
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.catalog.models import Category, Product, ProductReview
from apps.core.models import SiteSettings
from apps.notifications import telegram
from apps.orders.models import DeliveryZone, Order, OrderItem, OrderStatusHistory, PromoBroadcast

ADMIN_ONLY = (User.Role.SUPER_ADMIN,)
INPUT = "auth-input"


class SuperAdminView(RoleRequiredMixin, TemplateView):
    allowed_roles = ADMIN_ONLY
    panel = ""

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["panel"] = self.panel
        return ctx


# ---------------------------------------------------------------- Analitika

def _day_start(day):
    return timezone.make_aware(datetime.combine(day, time.min))


def analytics_data(now=None) -> dict:
    now = now or timezone.now()
    today = timezone.localdate(now)
    valid = Order.objects.exclude(status=Order.Status.CANCELLED)
    today_qs = valid.filter(created_at__gte=_day_start(today))

    revenue_today = today_qs.aggregate(s=Sum("total"))["s"] or Decimal(0)
    orders_today = today_qs.count()
    yesterday = valid.filter(created_at__gte=_day_start(today - timedelta(days=1)), created_at__lt=_day_start(today))
    revenue_yesterday = yesterday.aggregate(s=Sum("total"))["s"] or Decimal(0)

    # 14 kunlik tushum va buyurtmalar
    start14 = today - timedelta(days=13)
    by_day = {
        row["day"]: row
        for row in valid.filter(created_at__gte=_day_start(start14))
        .annotate(day=TruncDate("created_at"))
        .values("day")
        .annotate(revenue=Sum("total"), count=Count("id"))
    }
    days = [start14 + timedelta(days=i) for i in range(14)]

    # Bugun soatlar bo'yicha
    hours = defaultdict(int)
    for row in today_qs.annotate(h=ExtractHour("created_at")).values("h").annotate(c=Count("id")):
        hours[row["h"]] = row["c"]

    # Eng ko'p sotilgan taomlar (30 kun)
    since30 = _day_start(today - timedelta(days=29))
    line_total = ExpressionWrapper((F("base_price") + F("extras_price")) * F("quantity"), output_field=DecimalField())
    top_products = list(
        OrderItem.objects.filter(order__in=valid.filter(created_at__gte=since30), is_gift=False)
        .values("product_name")
        .annotate(qty=Sum("quantity"), revenue=Sum(line_total))
        .order_by("-qty")[:10]
    )

    # Kuryerlar: "Yo'lda" → "Yetkazildi" o'rtacha vaqti (30 kun)
    durations = defaultdict(list)
    delivered = (
        Order.objects.filter(status=Order.Status.DELIVERED, courier__isnull=False, updated_at__gte=since30)
        .prefetch_related("courier")
    )
    history = defaultdict(dict)
    for h in OrderStatusHistory.objects.filter(order__in=delivered, new_status__in=[Order.Status.ON_THE_WAY, Order.Status.DELIVERED]):
        history[h.order_id].setdefault(h.new_status, h.created_at)
    for o in delivered:
        h = history.get(o.pk, {})
        if Order.Status.ON_THE_WAY in h and Order.Status.DELIVERED in h:
            minutes = (h[Order.Status.DELIVERED] - h[Order.Status.ON_THE_WAY]).total_seconds() / 60
            if 0 < minutes < 600:
                durations[o.courier].append(minutes)
    couriers = sorted(
        ({"name": c.display_name, "avg": round(sum(v) / len(v)), "count": len(v)} for c, v in durations.items()),
        key=lambda r: r["avg"],
    )[:10]

    status_today = {
        Order.Status(row["status"]).label: row["c"]
        for row in Order.objects.filter(created_at__gte=_day_start(today)).values("status").annotate(c=Count("id"))
    }

    return {
        "kpi": {
            "revenueToday": float(revenue_today),
            "revenueYesterday": float(revenue_yesterday),
            "ordersToday": orders_today,
            "avgCheck": float(revenue_today / orders_today) if orders_today else 0,
            "activeNow": valid.exclude(status=Order.Status.DELIVERED).count(),
            "overdueNow": valid.exclude(status=Order.Status.DELIVERED).filter(
                created_at__lt=timezone.now() - timedelta(minutes=Order.OVERDUE_MINUTES)).count(),
            "customers": User.objects.filter(role=User.Role.CUSTOMER).count(),
        },
        "days": {
            "labels": [d.strftime("%d.%m") for d in days],
            "revenue": [float(by_day[d]["revenue"]) if d in by_day else 0 for d in days],
            "orders": [by_day[d]["count"] if d in by_day else 0 for d in days],
        },
        "hours": {"labels": [f"{h:02d}" for h in range(24)], "orders": [hours[h] for h in range(24)]},
        "today_orders": sum(hours.values()),  # 0 bo'lsa — bo'sh grafik o'rniga "Bugun hali buyurtma yo'q"
        "topProducts": {
            "labels": [p["product_name"] for p in top_products],
            "qty": [p["qty"] for p in top_products],
            "revenue": [float(p["revenue"] or 0) for p in top_products],
        },
        "couriers": couriers,
        "statusToday": status_today,
    }


class AdminHomeRedirectView(SuperAdminView):
    """/dashboard/admin/ — eski gorizontal menyuli bosh sahifa o'rniga: Super Admin'ning bosh sahifasi endi /admin/.
    Ruxsat tekshiruvi (mehmon → kirish oynasi, boshqa rol → 403) SuperAdminView'dan qoladi; eski havolalar ham ishlaydi."""

    def get(self, request, *args, **kwargs):
        return redirect("admin:index")


class AnalyticsView(SuperAdminView):
    """/dashboard/admin/analytics/ — Super Admin analitikasi (grafiklar, top taomlar, soatlar)."""

    template_name = "dashboard/admin_panel.html"
    panel = "super_admin_home"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["role_label"] = User.Role.SUPER_ADMIN.label
        ctx["analytics"] = analytics_data()
        ctx["pending_reviews"] = ProductReview.objects.filter(is_approved=False).count()
        return ctx


# ---------------------------------------------------------------- Yetkazish zonalari

class ZoneForm(forms.ModelForm):
    polygon = forms.CharField(widget=forms.HiddenInput)

    class Meta:
        model = DeliveryZone
        fields = ("name", "price", "free_from", "estimated_minutes", "color", "is_active", "polygon")
        labels = {
            "name": gettext_lazy("Zone name"),
            "price": gettext_lazy("Delivery price"),
            "free_from": gettext_lazy("Free delivery from (empty — general setting)"),
            "estimated_minutes": gettext_lazy("Delivery time (min)"),
            "color": gettext_lazy("Color"),
            "is_active": gettext_lazy("Active"),
        }
        widgets = {
            "name": forms.TextInput(attrs={"class": INPUT, "placeholder": "Chilonzor"}),
            "price": forms.NumberInput(attrs={"class": INPUT, "min": 0, "step": 1000}),
            "free_from": forms.NumberInput(attrs={"class": INPUT, "min": 0, "step": 1000}),
            "estimated_minutes": forms.NumberInput(attrs={"class": INPUT, "min": 5, "max": 240}),
            "color": forms.TextInput(attrs={"class": INPUT + " !p-1", "type": "color"}),
        }

    def clean_polygon(self):
        raw = self.cleaned_data["polygon"]
        try:
            pts = json.loads(raw) if isinstance(raw, str) else raw
            pts = [[round(float(lat), 6), round(float(lng), 6)] for lat, lng in pts]
        except (TypeError, ValueError):
            raise ValidationError(_("Draw the zone on the map.")) from None
        if len(pts) < 3:
            raise ValidationError(_("Draw at least 3 points on the map."))
        if len(pts) > 200 or not all(37 <= p[0] <= 46 and 55.9 <= p[1] <= 73.2 for p in pts):
            raise ValidationError(_("The zone must be inside Uzbekistan."))
        return pts

    def initial_polygon_json(self):
        """Xarita uchun boshlang'ich nuqtalar (faqat raqamlar — x-data ichiga xavfsiz)."""
        raw = self.data.get("polygon") if self.is_bound else self.instance.polygon
        try:
            pts = json.loads(raw) if isinstance(raw, str) else (raw or [])
            return json.dumps([[float(a), float(b)] for a, b in pts])
        except (TypeError, ValueError):
            return "[]"


class ZonesView(SuperAdminView):
    template_name = "dashboard/admin_zones.html"
    panel = "zones"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        zones = list(DeliveryZone.objects.all())
        edit_id = self.request.GET.get("edit")
        instance = next((z for z in zones if str(z.pk) == edit_id), None)
        form = kwargs.get("form") or ZoneForm(instance=instance, initial={"polygon": json.dumps(instance.polygon if instance else [])})
        site = SiteSettings.load()
        ctx.update(
            zones=zones,
            zones_data=[z.to_public() for z in zones],
            form=form,
            editing=kwargs.get("editing", instance),
            site_settings=site,
            restaurant=self._map_center(site),
        )
        return ctx

    @staticmethod
    def _map_center(site) -> dict:
        """Xarita markazi — filial (buyurtmalar shu yerda), filial bo'lmasa — sozlamalardagi oshxona nuqtasi."""
        from apps.branches.models import Branch

        branch = Branch.objects.filter(latitude__isnull=False, longitude__isnull=False).order_by("-is_active", "pk").first()
        if branch is not None:
            return branch.coords
        return {"lat": float(site.restaurant_lat), "lng": float(site.restaurant_lng)}

    def post(self, request, *args, **kwargs):
        action = request.POST.get("action")
        if action == "settings":
            site = SiteSettings.load()
            try:
                value = Decimal(request.POST.get("free_delivery_from") or "0")
                if value < 0:
                    raise InvalidOperation
            except InvalidOperation:
                messages.error(request, _("Enter a valid amount."))
                return redirect("dashboard:admin_zones")
            old = site.free_delivery_from
            site.free_delivery_from = value
            site.save(update_fields=["free_delivery_from"])
            log_action(AuditLog.Action.UPDATE, site, changes={"free_delivery_from": [str(old), str(value)]})
            messages.success(request, _("Free delivery threshold saved."))
        elif action == "delete":
            zone = get_object_or_404(DeliveryZone, pk=request.POST.get("id"))
            log_action(AuditLog.Action.DELETE, zone, object_repr=str(zone))
            zone.delete()
            messages.success(request, _("Zone deleted."))
        else:
            instance = DeliveryZone.objects.filter(pk=request.POST.get("id") or None).first()
            form = ZoneForm(request.POST, instance=instance)
            if not form.is_valid():
                return self.render_to_response(self.get_context_data(form=form, editing=instance))
            zone = form.save()
            log_action(AuditLog.Action.UPDATE if instance else AuditLog.Action.CREATE, zone)
            messages.success(request, _("Zone “%(name)s” saved.") % {"name": zone.name})
        return redirect("dashboard:admin_zones")


# ---------------------------------------------------------------- Top-100 mijozlar

class CustomersView(SuperAdminView):
    template_name = "dashboard/admin_customers.html"
    panel = "customers"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        top = telegram.top_customers(100)
        ctx.update(
            customers=top,
            reachable=sum(1 for u in top if u.telegram_id),
            telegram_ready=telegram.is_configured(),
            broadcasts=PromoBroadcast.objects.filter(audience=PromoBroadcast.Audience.TOP).prefetch_related("created_by")[:10],
        )
        return ctx

    def _validate(self, text: str) -> str | None:
        if not text:
            return _("Write the message text.")
        if len(text) > 3500:
            return _("The message is too long (max 3500 characters).")
        if not telegram.is_configured():
            return _("Telegram bot is not configured (TELEGRAM_BOT_TOKEN).")
        return None

    def _preview(self, request, text: str):
        """1-qadam: kimga va qanday ko'rinishda boradi — namuna va "N ta mijozga yuboriladi, rozimisiz?"."""
        recipients = list(telegram.broadcast_recipients(PromoBroadcast.Audience.TOP))
        sample = recipients[0] if recipients else None
        return self.render_to_response(self.get_context_data(
            draft=text, recipients_count=len(recipients),
            # Telegram'da HTML sifatida ko'rinadi (personalize matnni escape qiladi) — shablonda |safe bilan
            preview_text=telegram.personalize(text, sample) if sample else None,
            preview_name=sample.display_name if sample else "",
        ))

    def post(self, request, *args, **kwargs):
        """
        Ikki qadam: "Ko'rib chiqish" (namuna + soni) → "Ha, N ta mijozga yuborish". Tasdiqsiz yuborilmaydi;
        tasdiqlash paytida qabul qiluvchilar soni o'zgargan bo'lsa — namuna qayta ko'rsatiladi.
        """
        text = (request.POST.get("message") or "").strip()
        error = self._validate(text)
        if error:
            messages.error(request, error)
            return self.render_to_response(self.get_context_data(draft=text))
        if request.POST.get("action") != "send" or request.POST.get("confirmed") != "yes":
            return self._preview(request, text)
        recipients = telegram.broadcast_recipients(PromoBroadcast.Audience.TOP).count()
        if str(recipients) != request.POST.get("expected"):
            messages.warning(request, _("The number of recipients has changed — check the preview again."))
            return self._preview(request, text)
        if not recipients:
            messages.error(request, _("No customers connected to Telegram — nobody to send to."))
            return redirect("dashboard:admin_customers")
        b = PromoBroadcast.objects.create(
            audience=PromoBroadcast.Audience.TOP, message=text, created_by=request.user, recipients=recipients,
        )
        log_action(AuditLog.Action.CREATE, b, note=f"Top-100: {b.recipients} ta qabul qiluvchi")
        telegram.run_in_background(telegram.run_broadcast, b.pk)
        messages.success(request, _("Sending to %(n)s customers has started. Refresh the page to see the result.") % {"n": b.recipients})
        return redirect("dashboard:admin_customers")


# ---------------------------------------------------------------- Taomlar: narx, rasm, mavjudlik

def product_image(upload) -> ContentFile:
    """Yuklangan rasmni tekshiradi, kichraytiradi (800 px) va WebP ga o'tkazadi (shaffoflik saqlanadi)."""
    if upload.size > 8 * 1024 * 1024:
        raise ValueError(_("The photo is too large (max 8 MB)."))
    try:
        img = ImageOps.exif_transpose(Image.open(upload))
    except (UnidentifiedImageError, OSError):
        raise ValueError(_("This file is not an image.")) from None
    img = img.convert("RGBA")
    img.thumbnail((800, 800))
    buf = io.BytesIO()
    img.save(buf, "WEBP", quality=85)
    return ContentFile(buf.getvalue(), name=f"{uuid.uuid4().hex[:12]}.webp")


class ProductsView(SuperAdminView):
    template_name = "dashboard/admin_products.html"
    panel = "products"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["categories"] = Category.objects.prefetch_related("products__sizes").order_by("sort_order", "name")
        return ctx

    def post(self, request, *args, **kwargs):
        product = get_object_or_404(Product.objects.prefetch_related("sizes"), pk=request.POST.get("id"))
        changes = {}
        price_changed = False
        for size in product.sizes.all():
            raw = request.POST.get(f"size-{size.pk}")
            if raw is None:
                continue
            try:
                price = Decimal(raw)
                if price < 0 or price > 10_000_000:
                    raise InvalidOperation
            except InvalidOperation:
                messages.error(request, _("Invalid price for %(name)s.") % {"name": f"{product.name} {size.display_name}"})
                return redirect(f"{request.path}#p{product.pk}")
            if price != size.price:
                changes[f"price {size.display_name}"] = [str(size.price), str(price)]
                price_changed = True
                size.price = price
                size.save(update_fields=["price"])
        for flag in ("is_available", "is_active"):
            value = request.POST.get(flag) == "on"
            if getattr(product, flag) != value:
                changes[flag] = [getattr(product, flag), value]
                setattr(product, flag, value)
        if request.FILES.get("image"):
            try:
                product.image = product_image(request.FILES["image"])
            except ValueError as e:
                messages.error(request, str(e))
                return redirect(f"{request.path}#p{product.pk}")
            changes["image"] = ["", product.image.name]
        if changes:
            product.save()
            # Narx o'zgarishi alohida harakat sifatida (Audit Log filtrida oson topiladi)
            log_action(AuditLog.Action.PRICE_CHANGE if price_changed else AuditLog.Action.UPDATE, product, changes=changes)
            messages.success(request, _("“%(name)s” saved.") % {"name": product.name})
        return redirect(f"{request.path}#p{product.pk}")


# ---------------------------------------------------------------- Sharhlar

class ReviewsView(SuperAdminView):
    template_name = "dashboard/admin_reviews.html"
    panel = "reviews"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        qs = ProductReview.objects.select_related("product", "order").prefetch_related("user")
        ctx.update(pending=qs.filter(is_approved=False)[:50], approved=qs.filter(is_approved=True)[:20])
        return ctx

    def post(self, request, *args, **kwargs):
        review = get_object_or_404(ProductReview, pk=request.POST.get("id"))
        if request.POST.get("action") == "approve":
            review.is_approved = True
            review.save(update_fields=["is_approved"])
            log_action(AuditLog.Action.UPDATE, review, changes={"is_approved": [False, True]})
            messages.success(request, _("Review approved."))
        elif request.POST.get("action") == "hide":
            review.is_approved = False
            review.save(update_fields=["is_approved"])
            messages.success(request, _("Review hidden."))
        elif request.POST.get("action") == "delete":
            log_action(AuditLog.Action.DELETE, review, object_repr=str(review))
            review.delete()
            messages.success(request, _("Review deleted."))
        return redirect("dashboard:admin_reviews")
