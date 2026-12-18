from django.core.management.base import BaseCommand

from shajara.avlod import seed_blocks
from shajara.models import TarixBlok


class Command(BaseCommand):
    help = ("«Avlodlar tarixi» uchun boshlang'ich tarixiy bloklarni bazaga yuklaydi. "
            "Bazada bor blok (admin tahrirlagan bo'lishi mumkin) o'zgartirilmaydi.")

    def handle(self, *args, **options):
        added = seed_blocks(TarixBlok)
        self.stdout.write(self.style.SUCCESS(f"Yangi bloklar: {added}. Jami: {TarixBlok.objects.count()}."))
