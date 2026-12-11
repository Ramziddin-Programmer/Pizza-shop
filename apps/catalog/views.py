"""Sevimlilar (yurakcha) va rasmli sharhlar."""
import io
import json
import uuid

from django.core.files.base import ContentFile
from django.http import JsonResponse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_POST
from PIL import Image, ImageOps, UnidentifiedImageError

from apps.core.ratelimit import ratelimit
from apps.orders.models import Order

from .models import Favorite, Product, ProductReview

MAX_PHOTO_BYTES = 8 * 1024 * 1024
PHOTO_MAX_SIDE = 1280


def _json(request) -> dict:
    try:
        data = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _need_customer(request):
    if not request.user.is_authenticated:
        return JsonResponse({"ok": False, "login": True, "errors": {"form": _("Log in first.")}}, status=403)
    return None


@require_POST
@ratelimit("favorite", limit=60, window=60)
def toggle_favorite_view(request):
    denied = _need_customer(request)
    if denied:
        return denied
    try:
        product = Product.objects.published().get(pk=int(_json(request).get("productId")))
    except (Product.DoesNotExist, TypeError, ValueError):
        return JsonResponse({"ok": False, "errors": {"form": _("Dish not found.")}}, status=404)
    fav, created = Favorite.objects.get_or_create(user=request.user, product=product)
    if not created:
        fav.delete()
    return JsonResponse({"ok": True, "favorite": created})


def _process_photo(upload) -> ContentFile:
    """Rasmni tekshiradi, aylantiradi (EXIF), kichraytiradi va WebP qiladi. Rasm emas — ValueError."""
    if upload.size > MAX_PHOTO_BYTES:
        raise ValueError(_("The photo is too large (max 8 MB)."))
    try:
        img = Image.open(upload)
        img = ImageOps.exif_transpose(img).convert("RGB")
    except (UnidentifiedImageError, OSError):
        raise ValueError(_("This file is not an image.")) from None
    img.thumbnail((PHOTO_MAX_SIDE, PHOTO_MAX_SIDE))
    buf = io.BytesIO()
    img.save(buf, "WEBP", quality=82)
    return ContentFile(buf.getvalue(), name=f"{uuid.uuid4().hex}.webp")


@require_POST
@ratelimit("review", limit=5, window=60)
def create_review_view(request):
    """multipart/form-data: order (public_id), product, rating (1–5), text, photo (ixtiyoriy)."""
    denied = _need_customer(request)
    if denied:
        return denied
    p = request.POST
    order = Order.objects.filter(public_id=p.get("order") or None, user=request.user).first() if _uuid(p.get("order")) else None
    if order is None or order.status != Order.Status.DELIVERED:
        return JsonResponse({"ok": False, "errors": {"form": _("You can review only delivered orders.")}}, status=400)
    try:
        product_id, rating = int(p.get("product")), int(p.get("rating"))
    except (TypeError, ValueError):
        return JsonResponse({"ok": False, "errors": {"rating": _("Choose from 1 to 5 stars.")}}, status=400)
    if not 1 <= rating <= 5:
        return JsonResponse({"ok": False, "errors": {"rating": _("Choose from 1 to 5 stars.")}}, status=400)
    if not order.items.filter(product_id=product_id).exists():
        return JsonResponse({"ok": False, "errors": {"form": _("This dish was not in the order.")}}, status=400)
    if ProductReview.objects.filter(order=order, product_id=product_id).exists():
        return JsonResponse({"ok": False, "errors": {"form": _("You have already reviewed this dish.")}}, status=400)
    review = ProductReview(user=request.user, order=order, product_id=product_id, rating=rating, text=(p.get("text") or "").strip()[:1000])
    if request.FILES.get("photo"):
        try:
            review.photo = _process_photo(request.FILES["photo"])
        except ValueError as e:
            return JsonResponse({"ok": False, "errors": {"photo": str(e)}}, status=400)
    review.save()
    return JsonResponse({"ok": True, "message": _("Thank you! Your review will appear after moderation.")}, status=201)


def _uuid(value) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except ValueError:
        return False


@require_GET
def recommendation_view(request):
    """AI tavsiya: kirgan mijoz — buyurtmalar tarixi bo'yicha, mehmon / yangi mijoz — bozor xiti."""
    from .recommend import recommend

    rec = recommend(request.user)
    return JsonResponse({"ok": True, "recommendation": rec.to_public() if rec else None})
