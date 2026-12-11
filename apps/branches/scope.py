"""
Filial bo'yicha ko'rinish (data isolation):
  - Super Admin — hamma filial (yoki ?branch=<id> bilan tanlangani);
  - Menejer, oshpaz, kuryer va boshqa xodimlar — FAQAT o'ziga biriktirilgan filial.
    Filialga biriktirilmagan xodim hech narsa ko'rmaydi (xavfsiz standart).
"""
from .models import Branch


def requested_branch(request) -> Branch | None:
    """Super Admin uchun ?branch=<id> (GET yoki JSON body emas — faqat query)."""
    raw = request.GET.get("branch") or request.POST.get("branch")
    try:
        pk = int(raw)
    except (TypeError, ValueError):
        return None
    return Branch.objects.filter(pk=pk).first()


def branch_for(request) -> Branch | None:
    """Joriy so'rov uchun filial: xodim — o'zining; Super Admin — tanlangani (yoki None = hammasi)."""
    user = request.user
    if user.is_super_admin:
        return requested_branch(request)
    return Branch.objects.filter(pk=user.branch_id).first() if user.branch_id else None


def scope_orders(qs, request, branch: Branch | None = None):
    """Buyurtmalar ro'yxatini foydalanuvchining filialiga cheklaydi."""
    user = request.user
    if user.is_super_admin:
        branch = branch if branch is not None else requested_branch(request)
        return qs.filter(branch=branch) if branch else qs
    if not user.branch_id:
        return qs.none()
    return qs.filter(branch_id=user.branch_id)


def scope_users(qs, request, branch: Branch | None = None):
    user = request.user
    if user.is_super_admin:
        branch = branch if branch is not None else requested_branch(request)
        return qs.filter(branch_id=branch.pk) if branch else qs
    if not user.branch_id:
        return qs.none()
    return qs.filter(branch_id=user.branch_id)


def can_access_order(user, order) -> bool:
    if user.is_super_admin:
        return True
    return bool(user.branch_id) and order.branch_id == user.branch_id
