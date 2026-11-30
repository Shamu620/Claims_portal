"""Seed a throw-away database for end-to-end tests and Lighthouse (CI only).

Creates reference lists, ~80 claims and three users:
  e2e-admin (Admin), e2e-sub (Sub-Admin), e2e-first (must change password).
Refuses to run unless DEBUG is on or E2E_SEED_ALLOWED=1, so it can never touch production.
"""
import datetime
import os
import random

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from claim_handling.models import (
    Branch,
    Circumstance,
    Claim,
    ClaimTrigger,
    CoverType,
    Credit_LifeDetail,
    Handler,
    MotorClass,
    MotorDetail,
    Non_MotorDetail,
    Underwriter,
)
from claim_handling.reports import rebuild_summary
from user_accounts.models import MoreUserDetails

PASSWORD = os.getenv('E2E_PASSWORD', 'E2e-Passw0rd!x')


class Command(BaseCommand):
    help = 'Seed users and claims for end-to-end tests (never in production).'

    def handle(self, *args, **options):
        if not (settings.DEBUG or os.getenv('E2E_SEED_ALLOWED') == '1'):
            raise CommandError('Refusing to seed: set DEBUG=True or E2E_SEED_ALLOWED=1 on a throw-away database.')
        rng = random.Random(42)
        branches = [Branch.objects.get_or_create(name=n)[0]
                    for n in ('Nairobi CBD Central Branch', 'Mombasa Island Branch')]
        uws = [Underwriter.objects.get_or_create(name=n)[0]
               for n in ('APA Insurance', 'Jubilee Allianz', 'GA Insurance')]
        handlers = [Handler.objects.get_or_create(name=n)[0] for n in ('Amoit Grace', 'Omondi Juma')]
        mclass = MotorClass.objects.get_or_create(name='Private')[0]
        cover = CoverType.objects.get_or_create(name='Fire and Perils')[0]
        trigger = ClaimTrigger.objects.get_or_create(name='Death - Natural')[0]
        circ = {c: Circumstance.objects.get_or_create(name='Accident', category=c)[0]
                for c in ('Motor', 'Non_Motor', 'Credit_Life')}

        for username, role, must in (('e2e-admin', 'Admin', False), ('e2e-sub', 'Sub-Admin', False),
                                     ('e2e-first', 'Sub-Admin', True)):
            user, _ = User.objects.get_or_create(username=username, defaults={
                'first_name': 'E2E', 'last_name': role, 'email': f'{username}@example.com'})
            user.set_password(PASSWORD)
            user.save()
            MoreUserDetails.objects.update_or_create(details=user, defaults={
                'role': role, 'pf': username.replace('-', '')[:10].upper(), 'must_change_password': must})

        if Claim.objects.exists():
            self.stdout.write('Claims already present; users refreshed.')
            return
        today = timezone.localdate()
        for i in range(80):
            category = ('Motor', 'Non_Motor', 'Credit_Life')[i % 3]
            closed = i % 5 == 0
            intimation = today - datetime.timedelta(days=rng.randint(0, 120))
            claim = Claim.objects.create(
                category=category, intimation_date=intimation, date_of_loss=intimation - datetime.timedelta(days=2),
                name_of_insured=f'E2E Client {i:03d}', underwriter=rng.choice(uws), branch=rng.choice(branches),
                handler=rng.choice(handlers), circumstance=circ[category],
                status='Closed' if closed else 'Pending',
                sub_status=('Paid' if i % 2 else 'Rejected') if closed else
                ('Pending with underwriter' if i % 2 else 'Pending with client'),
                closure_date=today if closed else None, sum_insured=rng.randint(1, 900) * 1000)
            if category == 'Motor':
                MotorDetail.objects.create(claim=claim, registration_number=f'KDE{i:03d}A', motor_class=mclass)
            elif category == 'Non_Motor':
                Non_MotorDetail.objects.create(claim=claim, cover_type=cover)
            else:
                Credit_LifeDetail.objects.create(claim=claim, claim_trigger=trigger)
        rebuild_summary()
        self.stdout.write(self.style.SUCCESS('Seeded e2e data.'))
