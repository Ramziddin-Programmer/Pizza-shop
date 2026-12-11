"""
Ko'p filialli boshqaruv:
  - Filiallar (Super Admin): yaratish / tahrirlash (xaritadan joy, rasmlar, ish vaqti, karta / Click), filial sahifasi —
    xodimlar ro'yxati, tushum (naqd / karta), kuryerlar xaritasi;
  - Xodimlar (ierarxik): Super Admin — istalgan filialga Menejer va boshqa xodimlar; Menejer — faqat o'z filialiga
    Kuryer, Oshpaz, Oshpaz yordamchisi, Ofitsiant va boshqa lavozimlar. Parol tizim tomonidan generatsiya qilinadi
    va ekranda BIR MARTA ko'rinadi; "Parolni tiklash" — yana bir martalik parol;
  - Moliya: filiallar kesimida naqd va karta tushumi, kuryerlardagi (kassaga topshirilmagan) naqd pul;
  - Audit Log (faqat Super Admin);
  - Ofitsiant / boshqa lavozim xodimining bosh sahifasi.
"""
import json
import math
from datetime import timedelta
from decimal import Decimal

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_POST
from django.views.generic import TemplateView

from apps.accounts.backends import normalize_phone
from apps.accounts.models import User
from apps.accounts.passwords import issue_temporary_password
from apps.accounts.permissions import RoleRequiredMixin, role_required
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.branches.models import Branch, BranchPhoto
from apps.branches.scope import branch_for
from apps.core.db import atomic_all
from apps.orders.models import Order

from .admin_views import product_image

INPUT = "auth-input"
ADMIN = (User.Role.SUPER_ADMIN,)
MANAGERS = (User.Role.MANAGER, User.Role.SUPER_ADMIN)
# Kim kimni yarata oladi (ierarxiya)
ADMIN_CREATES = (
    User.Role.MANAGER, User.Role.COURIER, User.Role.COOK, User.Role.COOK_ASSISTANT, User.Role.WAITER, User.Role.OTHER,
)
MANAGER_CREATES = (User.Role.COURIER, User.Role.COOK, User.Role.COOK_ASSISTANT, User.Role.WAITER, User.Role.OTHER)
STAFF_ROLES = ADMIN_CREATES


def no_store(response):
    """Vaqtinchalik parol ko'rsatilgan sahifa brauzer keshida / "Orqaga" tugmasida qolmasin."""
    response["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    response["Pragma"] = "no-cache"
    return response


# ================================================================ Filiallar (Super Admin)

class BranchForm(forms.ModelForm):
    class Meta:
        model = Branch
        fields = (
            "name", "address", "phone", "latitude", "longitude", "opening_time", "closing_time",
            "card_number", "card_holder", "click_link", "is_active", "sort_order",
        )
        labels = {
            "name": gettext_lazy("Branch name"),
            "address": gettext_lazy("Address"),
            "phone": gettext_lazy("Phone"),
            "latitude": gettext_lazy("Latitude"),
            "longitude": gettext_lazy("Longitude"),
            "opening_time": gettext_lazy("Opens at"),
            "closing_time": gettext_lazy("Closes at"),
            "card_number": gettext_lazy("Card number for card / Click payments"),
            "card_holder": gettext_lazy("Card holder"),
            "click_link": gettext_lazy("Click payment link (optional)"),
            "is_active": gettext_lazy("Active (accepts orders)"),
            "sort_order": gettext_lazy("Order"),
        }
        widgets = {
            "name": forms.TextInput(attrs={"class": INPUT, "placeholder": "Chilonzor filiali"}),
            "address": forms.TextInput(attrs={"class": INPUT, "placeholder": "Bunyodkor ko'chasi, 12"}),
            "phone": forms.TextInput(attrs={"class": INPUT, "placeholder": "+998 90 000 00 00"}),
            "latitude": forms.NumberInput(attrs={"class": INPUT, "step": "0.000001", "x-model.number": "lat"}),
            "longitude": forms.NumberInput(attrs={"class": INPUT, "step": "0.000001", "x-model.number": "lng"}),
            "opening_time": forms.TimeInput(attrs={"class": INPUT + " [color-scheme:dark]", "type": "time"}, format="%H:%M"),
            "closing_time": forms.TimeInput(attrs={"class": INPUT + " [color-scheme:dark]", "type": "time"}, format="%H:%M"),
            "card_number": forms.TextInput(attrs={"class": INPUT, "placeholder": "8600 1234 5678 9012", "inputmode": "numeric", "autocomplete": "off"}),
            "card_holder": forms.TextInput(attrs={"class": INPUT, "placeholder": "ALIYEV BOBUR"}),
            "click_link": forms.URLInput(attrs={"class": INPUT, "placeholder": "https://my.click.uz/services/pay?..."}),
            "sort_order": forms.NumberInput(attrs={"class": INPUT, "min": 0}),
        }

    def clean(self):
        data = super().clean()
        lat, lng = data.get("latitude"), data.get("longitude")
        if lat is not None and lng is not None and not (37 <= lat <= 46 and 55.9 <= lng <= 73.2):
            raise ValidationError(_("Mark the branch on the map (inside Uzbekistan)."))
        return data


def save_photos(request, branch) -> int:
    n = 0
    for upload in request.FILES.getlist("photos")[:10]:
        try:
            image = product_image(upload)
        except ValueError as e:
            messages.error(request, str(e))
            continue
        BranchPhoto.objects.create(branch=branch, image=image, sort_order=branch.photos.count())
        n += 1
    return n


def _form_point(form) -> dict:
    """Xarita uchun boshlang'ich nuqta — faqat raqamlar (shablonda JS ga xavfsiz)."""
    def num(name):
        try:
            value = round(float(form[name].value()), 6)
        except (TypeError, ValueError):
            return None
        return value if math.isfinite(value) else None

    return {"lat": num("latitude"), "lng": num("longitude")}


class BranchesView(RoleRequiredMixin, TemplateView):
    allowed_roles = ADMIN
    template_name = "dashboard/branches.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        branches = list(Branch.objects.prefetch_related("photos"))
        staff_counts = dict(
            User.objects.filter(role__in=STAFF_ROLES, is_active=True, branch__isnull=False)
            .values("branch").annotate(n=Count("id")).values_list("branch", "n")
        )
        day = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
        today = dict(
            Order.objects.filter(created_at__gte=day).exclude(status=Order.Status.CANCELLED)
            .values("branch").annotate(n=Count("id")).values_list("branch", "n")
        )
        for b in branches:
            b.staff_count = staff_counts.get(b.pk, 0)
            b.orders_today = today.get(b.pk, 0)
        edit = next((b for b in branches if str(b.pk) == self.request.GET.get("edit")), None)
        form = kwargs.get("form") or BranchForm(instance=edit)
        center = edit.coords if edit else (branches[0].coords if branches else {"lat": 41.311081, "lng": 69.240562})
        ctx.update(
            panel="branches", branches=branches, form=form, editing=kwargs.get("editing", edit),
            form_point=_form_point(form),
            map_data={"center": center, "branches": [{**b.coords, "name": b.name, "id": b.pk} for b in branches]},
        )
        return ctx

    def post(self, request, *args, **kwargs):
        action = request.POST.get("action")
        if action == "photo_delete":
            photo = get_object_or_404(BranchPhoto, pk=request.POST.get("photo"))
            log_action(AuditLog.Action.DELETE, photo, object_repr=str(photo))
            photo.image.delete(save=False)
            photo.delete()
            messages.success(request, _("Photo deleted."))
            return redirect(f"{reverse('dashboard:branches')}?edit={photo.branch_id}")
        if action == "delete":
            branch = get_object_or_404(Branch, pk=request.POST.get("id"))
            if branch.orders.exists():
                messages.error(request, _("The branch has orders — deactivate it instead of deleting."))
            else:
                log_action(AuditLog.Action.DELETE, branch, object_repr=str(branch))
                branch.delete()
                messages.success(request, _("Branch deleted."))
            return redirect("dashboard:branches")

        instance = Branch.objects.filter(pk=request.POST.get("id") or None).first()
        before = {f: str(getattr(instance, f)) for f in BranchForm.Meta.fields} if instance else {}
        form = BranchForm(request.POST, instance=instance)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form, editing=instance))
        branch = form.save()
        photos = save_photos(request, branch)
        if instance:
            changes = {f: [before[f], str(getattr(branch, f))] for f in BranchForm.Meta.fields if before[f] != str(getattr(branch, f))}
            # Karta raqami jurnalga to'liq yozilmaydi
            if "card_number" in changes:
                changes["card_number"] = ["••••", branch.card_masked]
            log_action(AuditLog.Action.UPDATE, branch, changes=changes, note=f"+{photos} rasm" if photos else "")
        else:
            log_action(AuditLog.Action.CREATE, branch, note=f"{branch.address}; {photos} rasm")
        messages.success(request, _("Branch “%(name)s” saved.") % {"name": branch.name})
        return redirect("dashboard:branch_detail", pk=branch.pk)


@role_required(*ADMIN)
@require_POST
def branch_location_view(request, pk):
    """
    POST {lat, lng} — Super Admin filial joylashuvini xaritadan o'zgartiradi (filial sahifasidagi xarita).
    Yangi buyurtmalar shu nuqtaga qarab eng yaqin filialga tushadi va yetkazish narxi hisoblanadi.
    """
    from apps.orders.services import LAT_RANGE, LNG_RANGE

    branch = get_object_or_404(Branch, pk=pk)
    try:
        data = json.loads(request.body or b"{}")
        lat = Decimal(str(data.get("lat"))).quantize(Decimal("0.000001"))
        lng = Decimal(str(data.get("lng"))).quantize(Decimal("0.000001"))
    except (ValueError, TypeError, ArithmeticError, AttributeError):
        return JsonResponse({"ok": False, "error": _("Choose a point on the map.")}, status=400)
    if not (LAT_RANGE[0] <= lat <= LAT_RANGE[1] and LNG_RANGE[0] <= lng <= LNG_RANGE[1]):
        return JsonResponse({"ok": False, "error": _("The point must be in Uzbekistan.")}, status=400)
    old = (str(branch.latitude), str(branch.longitude))
    if old != (str(lat), str(lng)):
        branch.latitude, branch.longitude = lat, lng
        branch.save(update_fields=["latitude", "longitude"])
        log_action(
            AuditLog.Action.UPDATE, branch, note="Joylashuv xaritadan o'zgartirildi",
            changes={"latitude": [old[0], str(lat)], "longitude": [old[1], str(lng)]},
        )
    return JsonResponse({
        "ok": True, "branch": {"id": branch.pk, "name": branch.name, **branch.coords},
        "message": _("Branch location saved."),
    })


def finance_rows(orders, branches) -> list[dict]:
    """Har bir filial bo'yicha: buyurtmalar, naqd, karta (Karta + Click + Payme), jami, kuryerlardagi naqd."""
    delivered = orders.filter(status=Order.Status.DELIVERED)
    is_cash = Q(payment_method=Order.PaymentMethod.CASH)
    agg = {
        row["branch"]: row
        for row in delivered.values("branch").annotate(
            n=Count("id"),
            cash=Sum("total", filter=is_cash),
            card=Sum("total", filter=~is_cash),
            tips=Sum("courier_tip"),
        )
    }
    due = dict(
        delivered.filter(is_cash, cash_handed_over=False, courier__isnull=False)
        .values("branch").annotate(s=Sum("total")).values_list("branch", "s")
    )
    rows = []
    for b in branches:
        a = agg.get(b.pk, {})
        cash, card = a.get("cash") or Decimal(0), a.get("card") or Decimal(0)
        rows.append({
            "branch": b, "orders": a.get("n", 0), "cash": cash, "card": card, "total": cash + card,
            "tips": a.get("tips") or Decimal(0), "cash_due": due.get(b.pk) or Decimal(0),
        })
    return rows


def courier_cash_rows(branch) -> list[dict]:
    """Filial kuryerlari: kassaga topshirilishi kerak bo'lgan naqd pul."""
    couriers = list(User.objects.filter(role=User.Role.COURIER, branch_id=branch.pk).order_by("first_name"))
    stats = {
        row["courier"]: row
        for row in Order.objects.filter(
            branch=branch, status=Order.Status.DELIVERED, payment_method=Order.PaymentMethod.CASH,
            cash_handed_over=False, courier__isnull=False,
        ).values("courier").annotate(s=Sum("total"), n=Count("id"))
    }
    return [
        {"courier": c, "due": (stats.get(c.pk) or {}).get("s") or Decimal(0), "count": (stats.get(c.pk) or {}).get("n", 0)}
        for c in couriers
    ]


PERIODS = {"today": 0, "week": 6, "month": 29, "all": None}


def period_start(period: str):
    days = PERIODS.get(period, 0)
    if days is None:
        return None
    start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days)
    return start


class BranchDetailView(RoleRequiredMixin, TemplateView):
    """Super Admin filialni tanlab kirganda: barcha xodimlar, tushum, kuryerlar xaritasi, oxirgi buyurtmalar."""

    allowed_roles = ADMIN
    template_name = "dashboard/branch_detail.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        branch = get_object_or_404(Branch.objects.prefetch_related("photos"), pk=kwargs["pk"])
        period = self.request.GET.get("period", "today")
        start = period_start(period)
        orders = Order.objects.filter(branch=branch)
        if start:
            orders = orders.filter(created_at__gte=start)
        staff = list(User.objects.filter(branch_id=branch.pk).exclude(role=User.Role.CUSTOMER).order_by("role", "first_name"))
        ctx.update(
            panel="branches", branch=branch, period=period, periods=PERIODS,
            finance=finance_rows(orders, [branch])[0],
            active_orders=Order.objects.filter(branch=branch).exclude(status__in=Order.CLOSED_STATUSES).count(),
            staff=staff,
            staff_by_role=sorted(
                ((label, sum(1 for u in staff if u.role == value)) for value, label in User.Role.choices if value in STAFF_ROLES),
                key=lambda r: -r[1],
            ),
            couriers_cash=courier_cash_rows(branch),
            recent=Order.objects.filter(branch=branch).prefetch_related("courier").order_by("-created_at")[:15],
        )
        return ctx


# ================================================================ Xodimlar (ierarxik)

class StaffCreateForm(forms.Form):
    username = forms.RegexField(
        label=gettext_lazy("Login"), regex=r"^[a-zA-Z0-9_.]{3,32}$", max_length=32,
        error_messages={"invalid": gettext_lazy("3–32 Latin letters, digits, _ or .")},
        widget=forms.TextInput(attrs={"class": INPUT, "autocomplete": "off", "autocapitalize": "none"}),
    )
    first_name = forms.CharField(label=gettext_lazy("First name"), max_length=150, widget=forms.TextInput(attrs={"class": INPUT}))
    last_name = forms.CharField(label=gettext_lazy("Last name"), max_length=150, required=False, widget=forms.TextInput(attrs={"class": INPUT}))
    phone = forms.CharField(label=gettext_lazy("Phone (optional)"), max_length=32, required=False,
                            widget=forms.TextInput(attrs={"class": INPUT, "placeholder": "+998 90 123 45 67"}))
    role = forms.ChoiceField(label=gettext_lazy("Position"), widget=forms.Select(attrs={"class": INPUT, "x-model": "role"}))
    position = forms.CharField(
        label=gettext_lazy("Position name (for “Other”) or clarification"), max_length=60, required=False,
        widget=forms.TextInput(attrs={"class": INPUT, "placeholder": gettext_lazy("e.g. Cashier, Cleaner")}),
    )
    branch = forms.ModelChoiceField(
        label=gettext_lazy("Branch"), queryset=Branch.objects.all(), required=False,
        widget=forms.Select(attrs={"class": INPUT}), empty_label=None,
    )

    def __init__(self, *args, actor=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.actor = actor
        roles = ADMIN_CREATES if actor.is_super_admin else MANAGER_CREATES
        self.fields["role"].choices = [(r.value, r.label) for r in roles]
        if actor.is_super_admin:
            self.fields["branch"].required = True
        else:
            del self.fields["branch"]  # Menejer — faqat o'z filialiga

    def clean_username(self):
        username = self.cleaned_data["username"]
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError(_("This login is taken."))
        return username

    def clean_phone(self):
        raw = self.cleaned_data.get("phone")
        if not raw:
            return None
        phone = normalize_phone(raw)
        if not phone:
            raise ValidationError(_("Use the format +998 90 123 45 67"))
        # Xodimlar orasida noyob; xodimning shu raqamdagi shaxsiy mijoz profili bunga xalaqit bermaydi
        if User.objects.filter(phone=phone).exclude(role=User.Role.CUSTOMER).exists():
            raise ValidationError(_("This phone number is already registered."))
        return phone

    def clean(self):
        data = super().clean()
        if data.get("role") == User.Role.OTHER and not (data.get("position") or "").strip():
            self.add_error("position", _("Write the position name."))
        return data


def end_courier_shift(courier):
    """Menejer / admin kuryerni ishdan to'xtatdi (blok, parol tiklash, lavozim o'zgarishi) — smena yopiladi."""
    from apps.branches.models import CourierShift
    from apps.branches.shifts import close_shift

    close_shift(courier, CourierShift.EndReason.MANAGER)


class StaffManageView(RoleRequiredMixin, TemplateView):
    """
    /dashboard/staff/ — Super Admin: barcha filiallar xodimlari (filial bo'yicha filtr), Menejer yaratish;
    Menejer: faqat o'z filiali xodimlari (menejerlardan tashqari).
    """

    allowed_roles = MANAGERS
    template_name = "dashboard/staff.html"

    def staff_qs(self):
        user = self.request.user
        if user.is_super_admin:
            qs = User.objects.filter(role__in=STAFF_ROLES)
            branch = branch_for(self.request)
            return qs.filter(branch_id=branch.pk) if branch else qs
        if not user.branch_id:
            return User.objects.none()
        return User.objects.filter(role__in=MANAGER_CREATES, branch_id=user.branch_id)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        branch = branch_for(self.request)
        staff = list(self.staff_qs().order_by("role", "first_name"))
        branches = {b.pk: b for b in Branch.objects.all()}
        for s in staff:
            s.branch_obj = branches.get(s.branch_id)
        initial = {"branch": branch} if branch else {}
        ctx.update(
            panel="staff", branch=branch, staff=staff,
            branches=list(branches.values()) if user.is_super_admin else None,
            form=kwargs.get("form") or StaffCreateForm(actor=user, initial=initial),
            admins=User.objects.filter(role=User.Role.SUPER_ADMIN).order_by("username") if user.is_super_admin else None,
            all_branches=list(branches.values()),
        )
        return ctx

    def _back(self):
        url = reverse("dashboard:staff")
        b = self.request.POST.get("filter_branch") or self.request.GET.get("branch")
        return redirect(f"{url}?branch={b}" if b else url)

    def _show_password(self, target, password, *, created):
        """Vaqtinchalik parol — shu javobda bir marta (redirect / session / messages yo'q)."""
        ctx = self.get_context_data()
        ctx.update(temp_password=password, temp_user=target, temp_created=created)
        return no_store(self.render_to_response(ctx))

    def post(self, request, *args, **kwargs):
        actor = request.user
        action = request.POST.get("action")
        if action == "create":
            form = StaffCreateForm(request.POST, actor=actor)
            if not form.is_valid():
                return self.render_to_response(self.get_context_data(form=form))
            if not actor.is_super_admin and not actor.branch_id:
                messages.error(request, _("You are not assigned to a branch yet — ask the Super Admin."))
                return self._back()
            d = form.cleaned_data
            branch = d.get("branch") if actor.is_super_admin else Branch.objects.get(pk=actor.branch_id)
            with atomic_all():
                user = User(
                    username=d["username"], first_name=d["first_name"], last_name=d["last_name"] or "",
                    phone=d["phone"], role=d["role"], position=(d.get("position") or "").strip(),
                    branch_id=branch.pk, created_by=actor,
                )
                password = issue_temporary_password(user)
                log_action(
                    AuditLog.Action.CREATE, user, actor=actor,
                    note=f"Yangi xodim: {user.position_display}, filial: {branch.name}",
                )
            return self._show_password(user, password, created=True)

        target = get_object_or_404(self.staff_qs(), pk=request.POST.get("id"))
        if action == "reset":
            password = issue_temporary_password(target)  # eski sessiyalari ham yaroqsiz bo'ladi (parol xeshi o'zgardi)
            if target.is_courier and target.is_online:
                end_courier_shift(target)
                target.is_online = False
                target.save(update_fields=["is_online"])
            log_action(AuditLog.Action.PASSWORD_RESET, target, actor=actor, note="Vaqtinchalik parol berildi")
            return self._show_password(target, password, created=False)
        if action == "toggle":
            target.is_active = not target.is_active
            fields = ["is_active"]
            if not target.is_active and target.is_online:
                end_courier_shift(target)
                target.is_online = False
                fields.append("is_online")
            target.save(update_fields=fields)
            log_action(AuditLog.Action.UPDATE, target, changes={"is_active": [not target.is_active, target.is_active]}, actor=actor)
            messages.success(request, (_("“%(login)s” unblocked.") if target.is_active else _("“%(login)s” blocked.")) % {"login": target.username})
        elif action == "update" and actor.is_super_admin:
            # Super Admin: filial / lavozimni o'zgartirish
            old = {"branch": str(target.branch_id or ""), "role": target.role, "position": target.position}
            branch = Branch.objects.filter(pk=request.POST.get("branch") or None).first()
            role = request.POST.get("role")
            if role not in {r.value for r in ADMIN_CREATES} or branch is None:
                messages.error(request, _("Choose a branch and a position."))
                return self._back()
            target.branch_id, target.role = branch.pk, role
            target.position = (request.POST.get("position") or "").strip()[:60]
            if target.role != User.Role.COURIER:
                if target.is_online:
                    end_courier_shift(target)
                target.is_online = False
            target.save(update_fields=["branch", "role", "position", "is_online"])
            new = {"branch": str(branch.pk), "role": target.role, "position": target.position}
            changes = {k: [old[k], new[k]] for k in old if old[k] != new[k]}
            log_action(AuditLog.Action.ROLE_CHANGE if "role" in changes else AuditLog.Action.UPDATE, target, changes=changes, actor=actor)
            messages.success(request, _("“%(login)s” updated.") % {"login": target.username})
        elif action == "delete" and actor.is_super_admin:
            log_action(AuditLog.Action.DELETE, target, object_repr=f"{target.username} ({target.position_display})", actor=actor)
            name = target.username
            target.delete()  # buyurtmalardagi kuryer maydoni tozalanadi — tarix saqlanadi
            messages.success(request, _("Account “%(login)s” deleted.") % {"login": name})
        else:
            raise Http404
        return self._back()


# ================================================================ Moliya

class FinanceView(RoleRequiredMixin, TemplateView):
    """
    Super Admin: har bir filial bo'yicha alohida naqd va karta tushumi (+ jami);
    Menejer: faqat o'z filiali + kuryerlardagi naqd pulni kassaga qabul qilish.
    """

    allowed_roles = MANAGERS
    template_name = "dashboard/finance.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        period = self.request.GET.get("period", "today")
        start = period_start(period)
        orders = Order.objects.all()
        if start:
            orders = orders.filter(created_at__gte=start)
        branch = branch_for(self.request)
        if user.is_super_admin:
            branches = list(Branch.objects.all())
            shown = [branch] if branch else branches
        else:
            branches = None
            shown = [branch] if branch else []
        rows = finance_rows(orders, shown)
        totals = {k: sum((r[k] for r in rows), Decimal(0)) for k in ("cash", "card", "total", "cash_due", "tips")}
        totals["orders"] = sum(r["orders"] for r in rows)
        ctx.update(
            panel="finance", period=period, periods=PERIODS, branch=branch, branches=branches,
            rows=rows, totals=totals,
            couriers_cash=courier_cash_rows(branch) if branch else [],
        )
        return ctx

    def post(self, request, *args, **kwargs):
        from .staff_views import accept_cash

        courier = get_object_or_404(User, pk=request.POST.get("courier"), role=User.Role.COURIER)
        branch = branch_for(request)
        if not request.user.is_super_admin and courier.branch_id != request.user.branch_id:
            raise Http404
        n, total = accept_cash(courier, request.user, branch)
        if n:
            messages.success(request, _("Cash accepted from %(name)s: %(sum)s so'm (%(n)s orders).") % {
                "name": courier.display_name, "sum": f"{total:,.0f}".replace(",", " "), "n": n})
        else:
            messages.info(request, _("%(name)s has no cash to hand over.") % {"name": courier.display_name})
        url = reverse("dashboard:finance")
        return redirect(f"{url}?branch={branch.pk}" if branch and request.user.is_super_admin else url)


# ================================================================ Audit Log (faqat Super Admin)

class AuditLogView(RoleRequiredMixin, TemplateView):
    allowed_roles = ADMIN
    template_name = "dashboard/audit.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        g = self.request.GET
        qs = AuditLog.objects.all()
        if g.get("action") in AuditLog.Action.values:
            qs = qs.filter(action=g["action"])
        if g.get("q"):
            q = g["q"].strip()[:100]
            qs = qs.filter(Q(actor_repr__icontains=q) | Q(object_repr__icontains=q) | Q(ip__icontains=q) | Q(note__icontains=q))
        page = Paginator(qs, 50).get_page(g.get("page"))
        ctx.update(panel="audit", page=page, actions=AuditLog.Action.choices, current_action=g.get("action", ""), q=g.get("q", ""))
        return ctx


# ================================================================ Ofitsiant / boshqa lavozim

class StaffHomeView(RoleRequiredMixin, TemplateView):
    allowed_roles = (User.Role.WAITER, User.Role.OTHER)
    template_name = "dashboard/staff_home.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        branch = Branch.objects.filter(pk=user.branch_id).first() if user.branch_id else None
        orders = []
        if branch and user.role == User.Role.WAITER:
            # Ofitsiant: filialdagi stol va olib ketish buyurtmalari
            orders = (
                Order.objects.filter(branch=branch, delivery_type__in=(Order.DeliveryType.TABLE, Order.DeliveryType.PICKUP))
                .exclude(status__in=Order.CLOSED_STATUSES).prefetch_related("items").order_by("scheduled_at", "created_at")[:40]
            )
        ctx.update(panel="staff_home", branch=branch, orders=orders)
        return ctx


def branch_map_json(branch) -> str:
    return json.dumps({"branch": {"id": branch.pk, "name": branch.name, **branch.coords}} if branch else {})
