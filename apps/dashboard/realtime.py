"""
Real-time hodisalar: buyurtma yaratildi / holati o'zgardi / kuryer biriktirildi → xodim panellariga WebSocket orqali.

Guruhlar:
  staff.all          — Super Admin — hamma buyurtmalar (filialga biriktirilmagan boshqa xodimlar hech narsa olmaydi);
  staff.branch.<id>  — shu filial xodimlari (oshxona, menejer);
  courier.<id>       — kuryerning o'zi (faqat unga biriktirilgan buyurtmalar).

Panel xabarni olgach o'z feed'ini darhol qayta so'raydi (staff.js) va yangi buyurtma bo'lsa ovoz chaladi.
Hodisa tranzaksiya yakunlangandan keyin yuboriladi; kanal qatlami ishlamasa — jim (polling baribir ishlaydi).
"""
import logging

from asgiref.sync import async_to_sync
from django.db import transaction

logger = logging.getLogger(__name__)

EVENT_TYPE = "order.event"


def groups_for(order) -> list[str]:
    groups = ["staff.all"]
    if order.branch_id:
        groups.append(f"staff.branch.{order.branch_id}")
    if order.courier_id:
        groups.append(f"courier.{order.courier_id}")
    return groups


def send_event(order, event: str, extra_groups=()) -> None:
    from channels.layers import get_channel_layer

    layer = get_channel_layer()
    if layer is None:
        return
    message = {"type": EVENT_TYPE, "event": event, "order": order.pk, "status": order.status, "branch": order.branch_id}
    for group in [*groups_for(order), *extra_groups]:
        try:
            async_to_sync(layer.group_send)(group, message)
        except Exception:  # noqa: BLE001 — Redis o'chiq bo'lsa ham buyurtma jarayoni to'xtamasin
            logger.warning("WebSocket hodisasi yuborilmadi (%s)", group, exc_info=True)
            return


def order_event(order, event: str, *, old_courier_id: int | None = None) -> None:
    """Tranzaksiyadan keyin yuboradi. old_courier_id — buyurtma olingan kuryerning paneli ham yangilansin."""
    extra = (f"courier.{old_courier_id}",) if old_courier_id and old_courier_id != order.courier_id else ()
    transaction.on_commit(lambda: send_event(order, event, extra))
