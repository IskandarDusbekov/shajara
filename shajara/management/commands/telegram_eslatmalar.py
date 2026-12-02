"""Send the automatic Telegram reminders switched on in the admin panel
(Boshqaruv → Avtomatik eslatmalar).

cron runs it every hour (deploy/update.sh installs /etc/cron.d/e-shajara);
it only sends at SEND_HOUR Tashkent time, whatever the server's own clock
zone is, so nobody gets a reminder at night. --hozir sends right away.
"""
from django.core.management.base import BaseCommand
from django.utils import timezone

from shajara import messaging, telegram_bot

SEND_HOUR = 11


class Command(BaseCommand):
    help = "Avtomatik Telegram eslatmalarini yuborish"

    def add_arguments(self, parser):
        parser.add_argument("--hozir", action="store_true", help="Soatga qaramay hozir yuborish")

    def handle(self, *args, **options):
        if not options["hozir"] and timezone.localtime().hour != SEND_HOUR:
            return
        if not telegram_bot.enabled():
            self.stdout.write("Eslatmalar: bot ulanmagan — o'tkazib yuborildi")
            return
        done = messaging.run_reminders(background=False)
        if not done:
            self.stdout.write("Eslatmalar: hammasi o'chiq")
        for key, n in done.items():
            self.stdout.write(f"Eslatma «{messaging.REMINDERS[key]}»: {n} kishiga")
