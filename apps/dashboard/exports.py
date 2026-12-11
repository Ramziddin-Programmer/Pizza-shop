"""
Moliya hisobotlari — Excel (.xlsx). /dashboard/finance/export/?period=today|week|month|all[&branch=ID]

Varaqlar:
  1. Buyurtmalar     — har bir buyurtma: sana, filial, holat, to'lov, summalar, kuryer
  2. Kunlik tushum   — yetkazilgan buyurtmalar: kunlar bo'yicha naqd / karta / jami
  3. Kuryerlar       — yetkazganlari, yig'gan naqd puli, kassaga topshirmagani, choychaqa
  4. Filiallar       — moliya sahifasidagi jadval (Super Admin, barcha filiallar)

Ruxsat: Menejer (faqat o'z filiali) va Super Admin. Har bir yuklab olish Audit Log'ga yoziladi.
Maxfiylik: mijozlarning telefoni, ismi va manzili hisobotga KIRMAYDI (buxgalteriyaga kerak emas).
"""
from collections import defaultdict
from decimal import Decimal
from io import BytesIO

from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.utils import timezone

from apps.accounts.models import User
from apps.accounts.permissions import role_required
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.branches.models import Branch
from apps.branches.scope import branch_for
from apps.orders.models import Order

from .branch_views import MANAGERS, PERIODS, finance_rows, period_start

ZERO = Decimal(0)
PERIOD_LABELS = {"today": "Bugun", "week": "7 kun", "month": "30 kun", "all": "Hammasi"}
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _money(value) -> float:
    return float(value or 0)


def _local(dt):
    # Excel vaqt mintaqasini bilmaydi — Toshkent vaqti, tzinfo siz
    return timezone.localtime(dt).replace(tzinfo=None) if dt else None


def export_orders(request):
    """(orders queryset, filial yoki None, davr) — moliya sahifasi bilan bir xil cheklovlar."""
    user = request.user
    period = request.GET.get("period", "today")
    if period not in PERIODS:
        period = "today"
    branch = branch_for(request)
    orders = Order.objects.all()
    start = period_start(period)
    if start:
        orders = orders.filter(created_at__gte=start)
    if branch is not None:
        orders = orders.filter(branch=branch)
    elif not user.is_super_admin:
        orders = orders.none()  # filialsiz menejer — hech narsa
    return orders, branch, period


def _sheet(wb, title, headers, rows, money_cols=(), date_cols=(), widths=None):
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    ws = wb.create_sheet(title)
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="E8590C")
    for row in rows:
        ws.append(row)
    for col in money_cols:
        for (cell,) in ws.iter_rows(min_row=2, min_col=col, max_col=col):
            cell.number_format = "#,##0"
    for col in date_cols:
        for (cell,) in ws.iter_rows(min_row=2, min_col=col, max_col=col):
            cell.number_format = "dd.mm.yyyy hh:mm" if title != "Kunlik tushum" else "dd.mm.yyyy"
    for i, header in enumerate(headers, start=1):
        ws.column_dimensions[get_column_letter(i)].width = (widths or {}).get(i, max(12, len(header) + 2))
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    return ws


def build_workbook(orders, branch, period, user):
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    orders = orders.select_related("branch").order_by("created_at")
    couriers = {u.pk: u.display_name for u in User.objects.filter(pk__in=orders.exclude(courier_id=None).values("courier_id"))}

    # 1. Buyurtmalar
    rows = []
    for o in orders:
        rows.append([
            o.pk, _local(o.created_at), o.branch.name if o.branch_id else "", o.get_source_display(),
            o.get_delivery_type_display(), o.get_status_display(), o.get_payment_method_display(),
            o.get_payment_status_display(), _money(o.subtotal), _money(o.delivery_price),
            _money(o.auto_discount + o.discount), _money(o.bonus_used), _money(o.total), _money(o.courier_tip),
            couriers.get(o.courier_id, ""), "ha" if o.cash_handed_over else "",
        ])
    _sheet(
        wb, "Buyurtmalar",
        ["№", "Sana", "Filial", "Manba", "Turi", "Holati", "To'lov usuli", "To'lov holati", "Taomlar", "Yetkazish",
         "Chegirma", "Bonus", "Jami", "Choychaqa", "Kuryer", "Naqd kassaga topshirildi"],
        rows, money_cols=range(9, 15), date_cols=(2,), widths={2: 17, 3: 18, 15: 18},
    )

    # 2. Kunlik tushum (faqat yetkazilganlar)
    delivered = [o for o in orders if o.status == Order.Status.DELIVERED]
    days = defaultdict(lambda: {"n": 0, "cash": ZERO, "card": ZERO, "tips": ZERO})
    for o in delivered:
        d = days[timezone.localtime(o.created_at).date()]
        d["n"] += 1
        d["cash" if o.payment_method == Order.PaymentMethod.CASH else "card"] += o.total
        d["tips"] += o.courier_tip
    day_rows = [
        [day, v["n"], _money(v["cash"]), _money(v["card"]), _money(v["cash"] + v["card"]), _money(v["tips"])]
        for day, v in sorted(days.items())
    ]
    if day_rows:
        day_rows.append(["JAMI", sum(r[1] for r in day_rows), *[sum(r[i] for r in day_rows) for i in range(2, 6)]])
    _sheet(wb, "Kunlik tushum", ["Kun", "Buyurtmalar", "Naqd", "Karta / Click", "Jami", "Choychaqa"],
           day_rows, money_cols=range(3, 7), date_cols=(1,))

    # 3. Kuryerlar
    is_cash = Q(payment_method=Order.PaymentMethod.CASH)
    stats = (
        orders.filter(status=Order.Status.DELIVERED, courier__isnull=False).values("courier_id").annotate(
            n=Count("id"), cash=Sum("total", filter=is_cash),
            due=Sum("total", filter=is_cash & Q(cash_handed_over=False)), tips=Sum("courier_tip"),
        )
    )
    names = {u.pk: u for u in User.objects.filter(pk__in=[s["courier_id"] for s in stats])}
    courier_rows = []
    for s in stats:
        u = names.get(s["courier_id"])
        courier_rows.append([
            u.display_name if u else f"#{s['courier_id']}", u.phone if u and u.phone else "",
            s["n"], _money(s["cash"]), _money(s["due"]), _money(s["tips"]),
        ])
    courier_rows.sort(key=lambda r: -r[2])
    _sheet(wb, "Kuryerlar", ["Kuryer", "Telefon", "Yetkazgan", "Yig'gan naqd", "Kassaga topshirmagan", "Choychaqa"],
           courier_rows, money_cols=range(4, 7), widths={1: 22, 2: 15})

    # 4. Filiallar (Super Admin, umumiy ko'rinish)
    if user.is_super_admin and branch is None:
        branch_rows = [
            [r["branch"].name, r["orders"], _money(r["cash"]), _money(r["card"]), _money(r["total"]),
             _money(r["cash_due"]), _money(r["tips"])]
            for r in finance_rows(orders, list(Branch.objects.all()))
        ]
        _sheet(wb, "Filiallar", ["Filial", "Yetkazilgan", "Naqd", "Karta / Click", "Jami", "Kuryerlardagi naqd", "Choychaqa"],
               branch_rows, money_cols=range(3, 8), widths={1: 22})

    wb.properties.title = f"PizzaShop hisobot — {PERIOD_LABELS[period]}"
    wb.properties.creator = "PizzaShop"
    return wb


@role_required(*MANAGERS)
def finance_export_view(request):
    orders, branch, period = export_orders(request)
    wb = build_workbook(orders, branch, period, request.user)
    buf = BytesIO()
    wb.save(buf)
    today = timezone.localdate().strftime("%Y-%m-%d")
    scope = f"filial-{branch.pk}" if branch else "hammasi"
    filename = f"pizzashop-hisobot-{period}-{scope}-{today}.xlsx"
    log_action(
        AuditLog.Action.EXPORT, branch, request=request, object_repr=branch.name if branch else "Barcha filiallar",
        note=f"Moliya hisoboti (Excel): {PERIOD_LABELS[period]}, {orders.count()} ta buyurtma",
    )
    response = HttpResponse(buf.getvalue(), content_type=XLSX)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "no-store"
    return response
