from django.urls import path

from . import pages, views

app_name = "catalog"

urlpatterns = [
    path("api/favorites/toggle/", views.toggle_favorite_view, name="favorite_toggle"),
    path("api/reviews/", views.create_review_view, name="review_create"),
    path("api/recommendation/", views.recommendation_view, name="recommendation"),
    # Taom sahifasi (SEO, ulashish havolasi)
    path("menu/<slug:slug>/", pages.ProductDetailView.as_view(), name="product"),
]
