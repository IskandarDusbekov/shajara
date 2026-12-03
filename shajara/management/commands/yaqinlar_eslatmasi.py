"""Send the «Yaqinlarni eslash» reminders due this hour (shajara/yaqinlar.py).

cron runs it at the start of every hour (deploy/update.sh). Each user's
reminder goes at the hour they chose, Tashkent time; birthday greetings at
09:00. Running it twice in one hour sends nothing twice.

  --user <username>           list who the bot finds for that user
  --user <username> --hozir   and send them one reminder right now (to try it)
"""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from shajara import telegram_bot, yaqinlar


class Command(BaseCommand):
    help = "«Yaqinlarni eslash» eslatmalarini yuborish"

    def add_arguments(self, parser):
        parser.add_argument("--user", help="Faqat shu foydalanuvchi (username)")
        parser.add_argument("--hozir", action="store_true", help="--user ga hozir bitta eslatma yuborish")

    def handle(self, *args, **options):
        if options["user"]:
            user = get_user_model().objects.filter(username=options["user"]).first()
            if user is None:
                raise CommandError("Bunday foydalanuvchi yo'q")
            relatives = yaqinlar.find_relatives(user)
            self.stdout.write(f"{user.username}: {len(relatives)} ta yaqin qarindosh")
            for person, relation in relatives.values():
                self.stdout.write(f"  {relation:14} {person.full_name}")
            if options["hozir"]:
                if not telegram_bot.enabled():
                    raise CommandError("Bot ulanmagan")
                log = yaqinlar.send_checkin(user, force=True)
                self.stdout.write("Yuborildi" if log else "Yuborilmadi (Telegram ulanmagan yoki qarindosh yo'q)")
            return
        if not telegram_bot.enabled():
            self.stdout.write("Yaqinlar eslatmasi: bot ulanmagan — o'tkazib yuborildi")
            return
        done = yaqinlar.run()
        if any(done.values()):
            self.stdout.write(f"Yaqinlar eslatmasi: {done}")
