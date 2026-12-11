"""
Menejer / Super Admin: "🛵 Kuryerlar" bo'limi — faqat kuryerlar (boshqa xodimlar bilan aralashmaydi).

  /dashboard/couriers/          → filial kuryerlari: hozir ishdami, bugungi natija, jami smenalar
  /dashboard/couriers/<id>/     → bitta kuryerning ish tarixi: kunlar bo'yicha smenalar (boshladi–tugatdi, qancha ishladi,
                                  nechta buyurtma yetkazdi, qancha pul: naqd / karta, kuryer daromadi)

Menejer yangi kuryerni "Xodimlar" bo'limida ishga olishi bilan u shu ro'yxatda paydo bo'ladi.
Menejer faqat o'z filiali kuryerlarini ko'radi; Super Admin — hammasini (yoki ?branch= bilan tanlanganini).
"""
from collections import OrderedDict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Sum
from django.http import Http404
from django.utils import timezone
from django.views.generic import TemplateView

from apps.accounts.models import User
from apps.accounts.permissions import RoleRequiredMixin
from apps.branches import shifts
from apps.branches.models import Branch, CourierShift
from apps.branches.scope import branch_for, scope_users

from .staff_views import MANAGER_ROLES, _day_start

HISTORY_DAYS = 60
ZERO = Decimal("0")


def scoped_couriers(request, branch=None):
    return scope_users(User.objects.filter(role=User.Role.COURIER), request, branch)


def _hm(delta: timedelta) -> dict:
    h, m = shifts.hours_minutes(delta)
    return {"h": h, "m": m}


class CouriersView(RoleRequiredMixin, TemplateView):
    allowed_roles = MANAGER_ROLES
    template_name = "dashboard/couriers.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        request = self.request
        branch = branch_for(request)
        couriers = list(scoped_couriers(request, branch).order_by("-is_active", "-is_online", "-date_joined"))
        ids = [c.pk for c in couriers]
        now = timezone.now()
        day_start = _day_start()
        open_shifts = {s.courier_id: s for s in CourierShift.objects.filter(courier_id__in=ids, ended_at__isnull=True)}
        totals = {
            r["courier_id"]: r
            for r in CourierShift.objects.filter(courier_id__in=ids, ended_at__isnull=False)
            .values("courier_id").annotate(n=Count("id"), delivered=Sum("delivered_count"))
        }
        branches = {b.pk: b for b in Branch.objects.filter(pk__in={c.branch_id for c in couriers if c.branch_id})}
        rows = []
        for c in couriers:
            shift = open_shifts.get(c.pk)
            today = shifts.stats(c.pk, day_start)
            t = totals.get(c.pk, {})
            rows.append({
                "courier": c,
                "branch": branches.get(c.branch_id),
                "shift": shift,
                "shift_time": _hm(shift.duration(now)) if shift else None,
                "today": today,
                "today_earned": today["fees"] + today["tips"],
                "shifts_count": (t.get("n") or 0) + (1 if shift else 0),
                "delivered_total": (t.get("delivered") or 0) + (shifts.stats(c.pk, shift.started_at)["delivered_count"] if shift else 0),
            })
        ctx.update(
            panel="couriers", branch=branch, rows=rows,
            branches=Branch.objects.all() if request.user.is_super_admin else None,
            online_count=sum(1 for r in rows if r["courier"].is_online and r["courier"].is_active),
        )
        return ctx


class CourierDetailView(RoleRequiredMixin, TemplateView):
    allowed_roles = MANAGER_ROLES
    template_name = "dashboard/courier_detail.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        courier = scoped_couriers(self.request).filter(pk=kwargs["pk"]).first()
        if courier is None:
            raise Http404
        now = timezone.now()
        since = _day_start() - timedelta(days=HISTORY_DAYS - 1)
        history = list(CourierShift.objects.filter(courier_id=courier.pk, started_at__gte=since).order_by("-started_at"))

        current = next((s for s in history if s.is_open), None)
        live = shifts.live(current, now) if current else None

        days = OrderedDict()
        for s in history:
            if s.is_open:  # ochiq smena — hozirgi natija bilan (saqlanmagan)
                values = {k: live[k] for k in ("delivered_count", "revenue", "cash", "card", "fees", "tips")}
            else:
                values = {k: getattr(s, k) for k in ("delivered_count", "revenue", "cash", "card", "fees", "tips")}
            day = timezone.localtime(s.started_at).date()
            d = days.setdefault(day, {
                "date": day, "shifts": [], "seconds": 0, "delivered": 0,
                "revenue": ZERO, "cash": ZERO, "card": ZERO, "earned": ZERO,
            })
            dur = s.duration(now)
            d["shifts"].append({"shift": s, "time": _hm(dur), **values, "earned": values["fees"] + values["tips"]})
            d["seconds"] += dur.total_seconds()
            d["delivered"] += values["delivered_count"]
            d["revenue"] += values["revenue"]
            d["cash"] += values["cash"]
            d["card"] += values["card"]
            d["earned"] += values["fees"] + values["tips"]
        for d in days.values():
            d["time"] = _hm(timedelta(seconds=d["seconds"]))
            d["shifts"].reverse()  # kun ichida — xronologik

        period = {
            "days": len(days),
            "time": _hm(timedelta(seconds=sum(d["seconds"] for d in days.values()))),
            "delivered": sum(d["delivered"] for d in days.values()),
            "revenue": sum((d["revenue"] for d in days.values()), ZERO),
            "earned": sum((d["earned"] for d in days.values()), ZERO),
        }
        ctx.update(
            panel="couriers", courier=courier, branch=Branch.objects.filter(pk=courier.branch_id).first(),
            current=current, live=live, live_time=_hm(live["duration"]) if live else None,
            days=list(days.values()), period=period, history_days=HISTORY_DAYS,
        )
        return ctx
