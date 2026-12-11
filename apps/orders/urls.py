from django.urls import path

from . import customer, push_views, views

app_name = "orders"

urlpatterns = [
    path("api/checkout/quote/", views.quote_view, name="quote"),
    path("api/checkout/place/", views.place_order_view, name="place"),
    path("api/cart/sync/", views.cart_sync_view, name="cart_sync"),
    # Jonli kuzatish va qayta buyurtma
    path("orders/<uuid:public_id>/", customer.TrackOrderView.as_view(), name="track"),
    path("api/orders/<uuid:public_id>/status/", customer.order_status_view, name="status"),
    path("api/orders/<uuid:public_id>/reorder/", customer.reorder_view, name="reorder"),
    path("api/orders/<uuid:public_id>/cancel/", customer.cancel_order_view, name="cancel"),
    path("api/orders/<uuid:public_id>/rate/", customer.rate_order_view, name="rate"),
    path("api/push/subscribe/", push_views.push_subscribe_view, name="push_subscribe"),
    path("api/push/unsubscribe/", push_views.push_unsubscribe_view, name="push_unsubscribe"),
    path("api/orders/<uuid:public_id>/courier/", customer.courier_location_view, name="courier_location"),
    path("orders/<uuid:public_id>/pay/", customer.PaymentView.as_view(), name="pay"),
    path("orders/<uuid:public_id>/pay/claim/", customer.payment_claim_view, name="pay_claim"),
]
