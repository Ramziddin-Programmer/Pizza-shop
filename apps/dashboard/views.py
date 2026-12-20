"""
Xodimlar panellari.
  - Menejer / Super Admin: buyurtmalar doskasi (manzil koordinatalari, kuryer biriktirish), Aksiyalar
    (Baxtli soatlar va Telegram aksiya xabarlari).
Oshxona, kuryer, menejer va ombor panellari — staff_views.py.
"""
from django.contrib import messages
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.generic import TemplateView

from apps.accounts.models import User
from apps.accounts.permissions import RoleRequiredMixin
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.branches.models import Branch
from apps.branches.scope import branch_for, can_access_order, scope_orders, scope_users
from apps.notifications import telegram
from apps.orders.models import AbandonedCart, HappyHour, Order, PromoBroadcast

from .forms import BroadcastForm, HappyHourForm
from .staff_views import _int_id

STAFF_ROLES = (User.Role.MANAGER, User.Role.SUPER_ADMIN)


# Doskadagi holat tugmalari: (holat, matn). Mijozga Telegram xabari Order.set_status → notify_status_change orqali boradi.
BOARD_ACTIONS = [
    (Order.Status.ACCEPTED, "✅ Qabul qilindi"),
    (Order.Status.COOKING, "👨‍🍳 Tayyorlanmoqda"),
    (Order.Status.READY, "📦 Tayyor"),
    (Order.Status.ON_THE_WAY, "🛵 Kuryerga berildi"),
    (Order.Status.DELIVERED, "🏁 Yetkazildi"),
    (Order.Status.CANCELLED, "❌ Bekor qilish"),
]


class OrdersBoardView(RoleRequiredMixin, TemplateView):
    allowed_roles = STAFF_ROLES
    template_name = "dashboard/orders.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["panel"] = "orders"
        branch = branch_for(self.request)
        base = scope_orders(Order.objects.all(), self.request, branch)
        ctx["branch"] = branch
        ctx["branches"] = Branch.objects.all() if self.request.user.is_super_admin else None
        orders = list(
            base.exclude(status__in=(Order.Status.DELIVERED, Order.Status.CANCELLED))
            .select_related("promo_code", "branch").prefetch_related("courier")
            .prefetch_related("items")[:100]
        )
        for o in orders:
            # State machine: faqat keyingi mantiqiy holat (+ alohida "Bekor qilish" — sabab bilan)
            o.board_actions = [
                (s, label) for s, label in BOARD_ACTIONS
                if s == self.board_next(o) and s != Order.Status.CANCELLED
            ]
        ctx["orders"] = orders
        ctx["finished"] = (
            base.filter(status__in=(Order.Status.DELIVERED, Order.Status.CANCELLED))
            .prefetch_related("courier")
            .order_by("-updated_at")[:15]
        )
        # Faqat shu filial kuryerlari (boshqa filial kuryerlari bilan aralashmasin)
        couriers = scope_users(User.objects.filter(role=User.Role.COURIER, is_active=True), self.request, branch)
        ctx["couriers"] = couriers.order_by("-is_online", "first_name")
        return ctx

    @staticmethod
    def board_next(order):
        """Doskadagi "keyingi qadam" tugmasi: to'lov kutilayotganda — "To'lov keldi" formasi, yetkazishni — kuryer yopadi."""
        if order.status == Order.Status.PENDING_PAYMENT:
            return None  # "✅ To'lov keldi" formasi orqali
        nxt = order.next_status
        if nxt == Order.Status.DELIVERED and telegram.courier_closes(order):
            return None
        return nxt

    def _back(self, request):
        from django.urls import reverse

        url = reverse("dashboard:orders")
        return redirect(f"{url}?branch={request.POST['branch']}" if request.POST.get("branch") else url)

    def post(self, request, *args, **kwargs):
        order = get_object_or_404(Order, pk=_int_id(request.POST.get("order")))
        if not can_access_order(request.user, order):
            raise Http404
        if request.POST.get("action") == "status":
            return self.change_status(request, order)
        if request.POST.get("action") == "confirm_payment":
            from .staff_views import confirm_payment

            error = confirm_payment(order, request.user)
            if error:
                messages.error(request, error)
            else:
                messages.success(request, _("Payment for order #%(id)s confirmed.") % {"id": order.pk})
            return self._back(request)
        courier_id = request.POST.get("courier") or None
        courier = get_object_or_404(User, pk=_int_id(courier_id), role=User.Role.COURIER) if courier_id else None
        if courier is not None and not request.user.is_super_admin and courier.branch_id != request.user.branch_id:
            raise Http404
        from apps.branches.services import assign_courier

        changed = order.courier_id != (courier.pk if courier else None)
        error = assign_courier(order, courier, request.user)
        if error:
            messages.error(request, error)
        elif changed:
            messages.success(request, _("Courier updated for order #%(id)s") % {"id": order.pk})
        return self._back(request)

    def change_status(self, request, order):
        new_status = request.POST.get("status")
        reason = (request.POST.get("reason") or "").strip()[:200]
        if new_status not in dict(BOARD_ACTIONS):
            messages.error(request, _("Unknown status."))
        elif not order.is_active:
            messages.error(request, _("Order #%(id)s is already closed.") % {"id": order.pk})
        elif new_status == Order.Status.CANCELLED and not reason:
            messages.error(request, _("Order #%(id)s: specify the reason for cancellation.") % {"id": order.pk})
        elif new_status != Order.Status.CANCELLED and new_status != self.board_next(order):
            messages.error(request, _("Order #%(id)s: the status can only move forward to the next step.") % {"id": order.pk})
        elif new_status == Order.Status.DELIVERED and telegram.courier_closes(order):
            messages.error(request, _("Only the courier can close a delivery order (“✅ Delivered” in the courier panel)."))
        elif new_status == Order.Status.ON_THE_WAY and order.delivery_type == Order.DeliveryType.DELIVERY and not order.courier_id:
            messages.error(request, _("Assign a courier to order #%(id)s first.") % {"id": order.pk})
        elif not order.set_status(new_status, changed_by=request.user,
                                  note=f'{_("Orders board")}: {reason}' if reason else _("Orders board")):
            # Shu orada boshqa xodim yopib qo'ygan (set_status qatorni qulflab qayta tekshiradi)
            messages.error(request, _("Order #%(id)s is already closed.") % {"id": order.pk})
        else:
            messages.success(request, _("Order #%(id)s: %(status)s") % {"id": order.pk, "status": order.get_status_display()})
        return self._back(request)


class PromotionsView(RoleRequiredMixin, TemplateView):
    """
    Baxtli soatlar va Telegram aksiya xabarlari. Faqat Menejer va Super Admin.
    Menejer — FAQAT o'z filiali: Baxtli soatlarni o'z filiali uchun yaratadi / o'chiradi (umumiylarini faqat ko'radi),
    aksiya xabari faqat o'z filialidan buyurtma bergan mijozlarga boradi. Super Admin — hamma filial yoki umumiy.
    """

    allowed_roles = STAFF_ROLES
    template_name = "dashboard/promotions.html"

    def _own_branch(self):
        user = self.request.user
        return None if user.is_super_admin else Branch.objects.filter(pk=user.branch_id).first()

    def _can_manage(self, hh) -> bool:
        user = self.request.user
        return user.is_super_admin or (bool(user.branch_id) and hh.branch_id == user.branch_id)

    def get_context_data(self, **kwargs):
        from django.db.models import Q

        from .forms import scope_branch_field

        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        branch = self._own_branch()
        now = timezone.now()
        if user.is_super_admin:
            hh_qs = HappyHour.objects.select_related("branch")
            bc_qs = PromoBroadcast.objects.all()
        else:
            hh_qs = HappyHour.objects.filter(Q(branch__isnull=True) | Q(branch_id=user.branch_id)).select_related("branch")
            bc_qs = PromoBroadcast.objects.filter(branch_id=user.branch_id) if user.branch_id else PromoBroadcast.objects.none()
        happy_hours = list(hh_qs)
        for h in happy_hours:
            h.running_now = h.is_running(now)
            h.can_manage = self._can_manage(h)
        initial = {"min_orders": 3, "abandoned_hours": 2}
        ctx.update(
            panel="promotions",
            branch=branch,
            no_branch=not user.is_super_admin and branch is None,
            happy_hours=happy_hours,
            hh_form=kwargs.get("hh_form") or scope_branch_field(HappyHourForm(), user),
            bc_form=kwargs.get("bc_form") or scope_branch_field(
                BroadcastForm(initial={"audience": PromoBroadcast.Audience.ABANDONED, **initial}), user),
            broadcasts=bc_qs.prefetch_related("created_by")[:15],
            telegram_ready=telegram.is_configured(),
            audience_counts={
                a.value: telegram.broadcast_recipients(a.value, branch=branch, **initial).count() for a in PromoBroadcast.Audience
            },
            abandoned_total=AbandonedCart.objects.count() if branch is None else telegram.broadcast_recipients(
                PromoBroadcast.Audience.ABANDONED, branch=branch, **initial).count(),
            regular_total=len(telegram.regular_customer_ids(initial["min_orders"], branch=branch)),
        )
        return ctx

    def post(self, request, *args, **kwargs):
        from .forms import scope_branch_field

        user = request.user
        branch = self._own_branch()
        if not user.is_super_admin and branch is None:
            messages.error(request, _("You are not assigned to a branch. Ask the Super Admin."))
            return redirect("dashboard:promotions")
        action = request.POST.get("action")
        if action == "hh_create":
            form = scope_branch_field(HappyHourForm(request.POST), user)
            if not form.is_valid():
                return self.render_to_response(self.get_context_data(hh_form=form))
            hh = form.save(commit=False)
            if branch is not None:
                hh.branch = branch  # menejer — faqat o'z filiali uchun
            hh.created_by = user
            hh.save()
            log_action(AuditLog.Action.CREATE, hh)
            messages.success(request, _("Happy hours “%(title)s” created") % {"title": hh.title})
        elif action in ("hh_toggle", "hh_delete"):
            hh = get_object_or_404(HappyHour, pk=_int_id(request.POST.get("id")))
            if not self._can_manage(hh):
                messages.error(request, _("You can change only your own branch's happy hours."))
                return redirect("dashboard:promotions")
            if action == "hh_toggle":
                hh.is_active = not hh.is_active
                hh.save(update_fields=["is_active", "updated_at"])
                log_action(AuditLog.Action.UPDATE, hh, changes={"is_active": [not hh.is_active, hh.is_active]})
            else:
                log_action(AuditLog.Action.DELETE, hh, object_repr=str(hh))
                hh.delete()
        elif action == "broadcast":
            form = scope_branch_field(BroadcastForm(request.POST), user)
            if not form.is_valid():
                return self.render_to_response(self.get_context_data(bc_form=form))
            if not telegram.is_configured():
                messages.error(request, _("Telegram bot is not configured (TELEGRAM_BOT_TOKEN)."))
                return self.render_to_response(self.get_context_data(bc_form=form))
            b = form.save(commit=False)
            if branch is not None:
                b.branch = branch  # menejer — faqat o'z filiali mijozlariga
            b.created_by = user
            b.recipients = telegram.broadcast_recipients(
                b.audience, min_orders=b.min_orders, abandoned_hours=b.abandoned_hours, branch=b.branch).count()
            b.save()
            log_action(AuditLog.Action.CREATE, b, note=f"{b.recipients} ta qabul qiluvchi")
            telegram.run_in_background(telegram.run_broadcast, b.pk)
            messages.success(request, _("Sending to %(n)s customers has started. Refresh the page to see the result.") % {"n": b.recipients})
        return redirect("dashboard:promotions")
