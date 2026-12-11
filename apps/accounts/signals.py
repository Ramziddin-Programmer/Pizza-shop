"""
User o'chirilganda bog'liq qatorlar: FK lar cheklovsiz (db_constraint=False, loyiha avval ikki bazada edi),
shuning uchun Django o'zi CASCADE / SET_NULL qilmaydi — bu yerda qo'lda (avvalgi on_delete xatti-harakati bilan bir xil).
"""
from django.db.models.signals import pre_delete
from django.dispatch import receiver

from .models import User


@receiver(pre_delete, sender=User)
def cleanup_user_rows(sender, instance, **kwargs):
    from apps.accounts.models import Address, BonusTransaction
    from apps.branches.models import CourierLocation, CourierShift
    from apps.catalog.models import Favorite, ProductReview
    from apps.core.models import EventRequest
    from apps.orders.models import (
        AbandonedCart, HappyHour, Order, OrderRating, OrderStatusHistory, PromoBroadcast, PushSubscription,
    )

    pk = instance.pk
    # Avval CASCADE edi
    for model in (Address, Favorite, ProductReview, AbandonedCart, PushSubscription):
        model.objects.filter(user_id=pk).delete()
    CourierLocation.objects.filter(courier_id=pk).delete()
    CourierShift.objects.filter(courier_id=pk).delete()
    OrderRating.objects.filter(user_id=pk).update(user=None)
    OrderRating.objects.filter(courier_id=pk).update(courier=None)
    # Avval SET_NULL edi: buyurtmalar tarixi saqlanadi
    BonusTransaction.objects.filter(user_id=pk).delete()
    Order.objects.filter(user_id=pk).update(user=None)
    Order.objects.filter(courier_id=pk).update(courier=None)
    Order.objects.filter(payment_confirmed_by_id=pk).update(payment_confirmed_by=None)
    Order.objects.filter(cash_received_by_id=pk).update(cash_received_by=None)
    OrderStatusHistory.objects.filter(changed_by_id=pk).update(changed_by=None)
    HappyHour.objects.filter(created_by_id=pk).update(created_by=None)
    PromoBroadcast.objects.filter(created_by_id=pk).update(created_by=None)
    EventRequest.objects.filter(user_id=pk).update(user=None)
