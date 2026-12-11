"""python manage.py runcourierbot — alohida KURYER Telegram botini ishga tushiradi (bot/courier_bot.py)."""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Kuryer Telegram botini ishga tushiradi (TELEGRAM_COURIER_BOT_TOKEN)."

    def handle(self, *args, **options):
        from bot.courier_bot import run

        run()
