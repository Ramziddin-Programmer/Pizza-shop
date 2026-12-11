# PizzaShop — production image (web, bot va scheduler uchun bitta image).
#   docker compose build && docker compose up -d       (batafsil: docs/DEPLOY.md)
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Statik fayllar image ichida yig'iladi (WhiteNoise siqib beradi). Kalit faqat build uchun — ishlashda .env dagisi.
RUN DJANGO_SECRET_KEY=build-only DJANGO_DEBUG=False python manage.py collectstatic --noinput \
    && chmod +x deploy/entrypoint.sh \
    && useradd --create-home --uid 1000 app \
    && mkdir -p /app/media \
    && chown -R app:app /app/media

USER app
EXPOSE 8000
ENTRYPOINT ["/app/deploy/entrypoint.sh"]
# ASGI: HTTP + WebSocket (/ws/staff/). Caddy WebSocket ulanishlarini o'zi o'tkazadi.
CMD ["daphne", "-b", "0.0.0.0", "-p", "8000", "--proxy-headers", "config.asgi:application"]
