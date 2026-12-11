from django.db.models.signals import pre_delete
from django.dispatch import receiver

from .models import Branch


@receiver(pre_delete, sender=Branch)
def detach_staff(sender, instance, **kwargs):
    """Filial o'chirilsa (buyurtmasi bo'lmasa) — xodimlar filialsiz qoladi (FK cheklovi yo'q)."""
    from apps.accounts.models import User

    User.objects.filter(branch_id=instance.pk).update(branch=None, is_online=False)
