from django.core.management.base import BaseCommand, CommandError

from core.models import SiteWordSnapshot
from core.word_statistics import rebuild_word_snapshot


class Command(BaseCommand):
    help = 'Build shared site word statistics ahead of the next page view.'

    def handle(self, **options):
        row, _ = SiteWordSnapshot.objects.get_or_create(pk=1)
        if not rebuild_word_snapshot(row):
            raise CommandError('İçerik değişti. Komutu tekrar çalıştırın.')
        self.stdout.write('Kelime istatistikleri hazır.')
