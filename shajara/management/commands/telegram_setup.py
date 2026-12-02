"""Point the Telegram bot at this site: `manage.py telegram_setup`.

Run after deploying (deploy/update.sh does it). Safe to repeat. Does nothing
when the bot isn't configured in .env.
"""
from django.conf import settings
from django.core.management.base import BaseCommand
from django.urls import reverse

from shajara import telegram_bot


class Command(BaseCommand):
    help = "Telegram bot webhook'ini shu saytga o'rnatadi"

    def handle(self, *args, **options):
        if not telegram_bot.enabled():
            self.stdout.write("Telegram: o'chiq (.env da TELEGRAM_BOT_TOKEN va TELEGRAM_BOT_USERNAME yo'q)")
            return
        if not settings.SITE_URL.startswith("https://"):
            self.stdout.write(self.style.ERROR(
                "Telegram: SITE_URL https://... bo'lishi kerak (.env), masalan SITE_URL=https://e-shajara.uz"))
            return
        secret = settings.TELEGRAM_WEBHOOK_SECRET
        url = settings.SITE_URL + reverse("telegram_webhook", args=[secret])
        ok = telegram_bot.call("setWebhook", url=url, secret_token=secret,
                               allowed_updates=["message", "callback_query"], max_connections=10)
        me = telegram_bot.call("getMe")
        telegram_bot.call("setMyDescription", description=(
            "e-Shajara — oila shajarasini birga tuzing, yetti avlodni saqlang. "
            "Saytga ro'yxatdan o'tish va kirish shu bot orqali."))
        telegram_bot.call("setMyShortDescription", short_description="e-Shajara saytiga kirish va ro'yxatdan o'tish")
        if ok and me:
            self.stdout.write(self.style.SUCCESS(f"Telegram: OK — @{me.get('username')} webhook o'rnatildi"))
        else:
            self.stdout.write(self.style.ERROR(
                "Telegram: XATO — token noto'g'ri yoki serverdan api.telegram.org ga ulanib bo'lmadi (logni ko'ring)"))
