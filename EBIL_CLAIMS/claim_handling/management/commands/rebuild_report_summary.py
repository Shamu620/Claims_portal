"""Rebuild the pre-aggregated report table (ClaimMonthlySummary) from scratch."""
from django.core.management.base import BaseCommand

from claim_handling.reports import rebuild_summary


class Command(BaseCommand):
    help = 'Rebuild the monthly report summary table from every claim.'

    def handle(self, *args, **options):
        rows = rebuild_summary()
        self.stdout.write(self.style.SUCCESS(f'Report summary rebuilt: {rows} rows.'))
