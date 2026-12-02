"""Point the Telegram bot at this site: `manage.py telegram_setup`.

Run after deploying (deploy/update.sh does it). Safe to repeat. The Telegram
buttons appear on the site only after this succeeds for the bot in .env.
"""
from django.core.management.base import BaseCommand

from shajara import telegram_bot


class Command(BaseCommand):
    help = "Telegram bot webhook'ini shu saytga o'rnatadi va tekshiradi"

    def handle(self, *args, **options):
        ok, text = telegram_bot.connect()
        if not telegram_bot.configured():
            self.stdout.write("Telegram: o'chiq (.env da TELEGRAM_BOT_TOKEN va TELEGRAM_BOT_USERNAME yo'q)")
        elif ok:
            self.stdout.write(self.style.SUCCESS(f"Telegram: OK — {text}"))
        else:
            self.stdout.write(self.style.ERROR(f"Telegram: XATO — {text}"))
