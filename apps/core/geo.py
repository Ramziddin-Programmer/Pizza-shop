"""Masofa hisoblash (yetkazib berish narxi uchun)."""
import math
from decimal import ROUND_HALF_UP, Decimal

EARTH_RADIUS_KM = 6371.0088
# To'g'ri chiziq (havo) masofasini ko'chalar bo'ylab yo'lga yaqinlashtirish koeffitsiyenti
ROAD_FACTOR = 1.3


def haversine_km(lat1, lng1, lat2, lng2) -> float:
    """Ikki nuqta orasidagi to'g'ri chiziq masofasi (km)."""
    lat1, lng1, lat2, lng2 = map(lambda v: math.radians(float(v)), (lat1, lng1, lat2, lng2))
    a = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def road_distance_km(lat1, lng1, lat2, lng2) -> Decimal:
    """Taxminiy yo'l masofasi (km, 0.01 aniqlikda). Frontend ham aynan shu formulani ishlatadi (app.js)."""
    km = haversine_km(lat1, lng1, lat2, lng2) * ROAD_FACTOR
    return Decimal(str(km)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
