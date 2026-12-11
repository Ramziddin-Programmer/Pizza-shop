"""WebSocket: /ws/staff/ — xodim panellari uchun buyurtma hodisalari (apps/dashboard/realtime.py)."""
from urllib.parse import urlparse

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.conf import settings


@database_sync_to_async
def _groups_for_user(user) -> list[str]:
    if not user or not user.is_authenticated or not user.is_active or not user.is_employee:
        return []
    if user.is_courier:
        return [f"courier.{user.pk}"]
    # Super Admin istalgan filial panelini ochadi — hamma hodisalarni oladi
    if user.role == user.Role.SUPER_ADMIN:
        return ["staff.all"]
    # Filialga biriktirilmagan xodim hech narsa olmaydi (apps/branches/scope.py bilan bir xil qoida)
    if not user.branch_id:
        return []
    return [f"staff.branch.{user.branch_id}"]


def same_origin(scope) -> bool:
    """
    Cross-site WebSocket hijacking'dan himoya: brauzer yuborgan Origin sahifaning o'z manzili (Host) yoki
    CSRF_TRUSTED_ORIGINS dan biri bo'lishi shart. ALLOWED_HOSTS=* bo'lsa ham ishlaydi.
    Origin yo'q (brauzer emas) — sessiya cookie'si baribir kerak.
    """
    headers = dict(scope.get("headers") or [])
    origin = headers.get(b"origin", b"").decode("latin-1").strip()
    if not origin:
        return True
    host = headers.get(b"host", b"").decode("latin-1").strip().lower()
    parsed = urlparse(origin)
    if parsed.netloc.lower() == host:
        return True
    return origin.rstrip("/") in {o.rstrip("/") for o in getattr(settings, "CSRF_TRUSTED_ORIGINS", [])}


class StaffConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        self.groups_joined = await _groups_for_user(self.scope.get("user")) if same_origin(self.scope) else []
        if not self.groups_joined:
            await self.close(code=4403)  # mijoz / mehmon / begona sayt — ruxsat yo'q
            return
        for group in self.groups_joined:
            await self.channel_layer.group_add(group, self.channel_name)
        await self.accept()
        await self.send_json({"type": "hello", "groups": len(self.groups_joined)})

    async def disconnect(self, code):
        for group in getattr(self, "groups_joined", []):
            await self.channel_layer.group_discard(group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        if content.get("type") == "ping":  # brauzer ulanish tirikligini tekshiradi
            await self.send_json({"type": "pong"})

    async def order_event(self, message):
        await self.send_json({k: message[k] for k in ("event", "order", "status", "branch")} | {"type": "order"})
