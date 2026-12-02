"""Preview the data-cleaning report of migration 0030 without changing anything.

Useful on a database (e.g. production) that has run 0029 but not 0030 yet:
it lists every value that cannot be mapped and every row that breaks a rule.
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.migrations.loader import MigrationLoader


class _Rollback(Exception):
    pass


class Command(BaseCommand):
    help = 'Dry-run the reference-data mapping (migration 0030) and print the problem report.'

    def handle(self, *args, **options):
        loader = MigrationLoader(connection)
        applied = loader.applied_migrations
        if ('claim_handling', '0030_map_reference_data') in applied:
            self.stdout.write(self.style.SUCCESS('Reference data is already mapped (0030 applied). Nothing to check.'))
            return
        if ('claim_handling', '0029_reference_tables') not in applied:
            raise CommandError('Run `python manage.py migrate claim_handling 0029` first. It only creates the '
                               'empty reference tables, which this check needs.')

        from importlib import import_module
        mapping = import_module('claim_handling.migrations.0030_map_reference_data')
        apps = loader.project_state(('claim_handling', '0029_reference_tables')).apps
        problems = []
        try:
            with transaction.atomic():
                problems = mapping.run_all(apps)
                raise _Rollback
        except _Rollback:
            pass
        if problems:
            self.stdout.write(self.style.ERROR(f'{len(problems)} problem(s) must be fixed before migrating:'))
            for problem in problems:
                self.stdout.write(f'  - {problem}')
        else:
            self.stdout.write(self.style.SUCCESS('All values map cleanly. `python manage.py migrate` is safe.'))
