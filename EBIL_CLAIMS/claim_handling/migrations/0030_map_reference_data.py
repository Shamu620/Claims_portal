"""Step 2 of 3 (strict data model): the data-cleaning migration.

1. Seeds the reference tables with the canonical lists (claim_handling/reference_seed.py).
2. Maps every existing free-text value onto a reference row. Matching ignores
   case and repeated spaces, so "paid " and "Paid" are the same value.
3. Normalises status / sub-status spelling to the canonical enum values.
4. Checks every rule that 0031 turns into a database constraint.

If anything cannot be mapped or breaks a rule, the migration STOPS before any
constraint is switched on and prints a report listing the values and claim IDs.
Fix those rows (or add the missing values to the lists) and run it again.

Escape hatch, for values that are genuine but missing from the lists:
    EBIL_AUTO_CREATE_UNMAPPED=1 python manage.py migrate
creates each unmapped value as an INACTIVE reference row (kept on old claims,
not offered for new ones) so an admin can review it in Settings -> Lists.

Preview the report without changing anything: `python manage.py check_reference_data`.
"""
import os

from django.db import migrations
from django.db.models import F, Q

from claim_handling.reference_seed import SEED

PENDING_SUBS = ('Pending with underwriter', 'Pending with client')
CLOSED_SUBS = ('Paid', 'Rejected')
STATUSES = ('Pending', 'Closed')
CATEGORIES = ('Motor', 'Non_Motor', 'Credit_Life')


def norm(value):
    return ' '.join(str(value or '').split()).lower()


class MappingError(Exception):
    pass


# (model holding the text, text field, temp FK field, reference model, scoped by category?)
FIELD_MAP = [
    ('Claim', 'branch', 'branch_ref', 'Branch', False),
    ('Claim', 'underwriter', 'underwriter_ref', 'Underwriter', False),
    ('Claim', 'handler', 'handler_ref', 'Handler', False),
    ('Claim', 'circumstance', 'circumstance_ref', 'Circumstance', True),
    ('MotorDetail', 'motor_class', 'motor_class_ref', 'MotorClass', False),
    ('MotorDetail', 'assessor', 'assessor_ref', 'Assessor', False),
    ('Non_MotorDetail', 'cover_type', 'cover_type_ref', 'CoverType', False),
    ('Credit_LifeDetail', 'claim_trigger', 'claim_trigger_ref', 'ClaimTrigger', False),
]


def seed(apps):
    for model_name, values in SEED.items():
        Model = apps.get_model('claim_handling', model_name)
        if model_name == 'Circumstance':
            for category, names in values.items():
                existing = {norm(n) for n in Model.objects.filter(category=category).values_list('name', flat=True)}
                Model.objects.bulk_create([Model(name=n, category=category) for n in names
                                           if norm(n) not in existing])
        else:
            existing = {norm(n) for n in Model.objects.values_list('name', flat=True)}
            Model.objects.bulk_create([Model(name=n) for n in values if norm(n) not in existing])


def map_references(apps, problems, auto_create):
    for holder_name, text_field, fk_field, ref_name, scoped in FIELD_MAP:
        Holder = apps.get_model('claim_handling', holder_name)
        Ref = apps.get_model('claim_handling', ref_name)
        category_path = 'category' if holder_name == 'Claim' else 'claim__category'

        if scoped:
            lookup = {(r.category, norm(r.name)): r for r in Ref.objects.all()}
            pairs = Holder.objects.values_list(category_path, text_field).distinct()
        else:
            lookup = {norm(r.name): r for r in Ref.objects.all()}
            pairs = [(None, v) for v in Holder.objects.values_list(text_field, flat=True).distinct()]

        for category, raw in pairs:
            if raw is None or str(raw).strip() == '':
                if text_field == 'assessor':
                    continue  # optional field
                ids = list(Holder.objects.filter(Q(**{f'{text_field}__isnull': True}) | Q(**{text_field: ''}))
                           .values_list('pk', flat=True)[:20])
                problems.append(f'{holder_name}.{text_field} is empty on claims {ids}')
                continue
            key = (category, norm(raw)) if scoped else norm(raw)
            ref = lookup.get(key)
            if ref is None:
                if auto_create:
                    kwargs = {'name': ' '.join(str(raw).split()), 'is_active': False}
                    if scoped:
                        kwargs['category'] = category
                    ref = Ref.objects.create(**kwargs)
                    lookup[key] = ref
                else:
                    flt = {text_field: raw}
                    if scoped:
                        flt[category_path] = category
                    ids = list(Holder.objects.filter(**flt).values_list('pk', flat=True)[:20])
                    where = f' (category {category})' if scoped else ''
                    problems.append(f'{holder_name}.{text_field} = {raw!r}{where} is not in the {ref_name} list; '
                                    f'claims {ids}')
                    continue
            flt = {text_field: raw}
            if scoped:
                flt[category_path] = category
            Holder.objects.filter(**flt).update(**{fk_field: ref})


def normalise_enums(apps, problems):
    Claim = apps.get_model('claim_handling', 'Claim')

    canonical_status = {norm(s): s for s in STATUSES}
    for raw in Claim.objects.values_list('status', flat=True).distinct():
        fixed = canonical_status.get(norm(raw))
        if fixed is None:
            ids = list(Claim.objects.filter(status=raw).values_list('pk', flat=True)[:20])
            problems.append(f'status = {raw!r} is not Pending/Closed; claims {ids}')
        elif fixed != raw:
            Claim.objects.filter(status=raw).update(status=fixed)

    canonical_sub = {norm(s): s for s in PENDING_SUBS + CLOSED_SUBS}
    for raw in Claim.objects.exclude(sub_status__isnull=True).values_list('sub_status', flat=True).distinct():
        fixed = canonical_sub.get(norm(raw))
        if fixed is not None and fixed != raw:
            Claim.objects.filter(sub_status=raw).update(sub_status=fixed)

    for raw in Claim.objects.values_list('category', flat=True).distinct():
        if raw not in CATEGORIES:
            ids = list(Claim.objects.filter(category=raw).values_list('pk', flat=True)[:20])
            problems.append(f'category = {raw!r} is not a known category; claims {ids}')

    Claim.objects.filter(notes__isnull=True).update(notes='')


def check_rules(apps, problems):
    Claim = apps.get_model('claim_handling', 'Claim')
    rules = [
        ('pending claim with a missing or non-pending sub-status',
         Q(status='Pending') & (Q(sub_status__isnull=True) | ~Q(sub_status__in=PENDING_SUBS))),
        ('closed claim with a missing or non-closed sub-status',
         Q(status='Closed') & (Q(sub_status__isnull=True) | ~Q(sub_status__in=CLOSED_SUBS))),
        ('closed claim without a closure date', Q(status='Closed', closure_date__isnull=True)),
        ('date of loss after the intimation date', Q(date_of_loss__gt=F('intimation_date'))),
        ('closure date before the intimation date', Q(closure_date__lt=F('intimation_date'))),
        ('DV issue date before the intimation date', Q(date_dv_issued__lt=F('intimation_date'))),
        ('DV return date before the DV issue date', Q(date_dv_returned__lt=F('date_dv_issued'))),
        ('negative amount', Q(sum_insured__lt=0) | Q(dv_amount__lt=0) | Q(amount_paid__lt=0)),
    ]
    for label, condition in rules:
        ids = list(Claim.objects.filter(condition).values_list('pk', flat=True)[:20])
        if ids:
            total = Claim.objects.filter(condition).count()
            problems.append(f'{total} {label}: claims {ids}{" ..." if total > 20 else ""}')

    MotorDetail = apps.get_model('claim_handling', 'MotorDetail')
    ids = list(MotorDetail.objects.filter(Q(registration_number='') | Q(registration_number__isnull=True))
               .values_list('pk', flat=True)[:20])
    if ids:
        problems.append(f'motor claims without a registration number: {ids}')


def run_all(apps, dry_run=False):
    problems = []
    auto_create = os.getenv('EBIL_AUTO_CREATE_UNMAPPED', '').strip().lower() in ('1', 'true', 'yes')
    seed(apps)
    map_references(apps, problems, auto_create)
    normalise_enums(apps, problems)
    check_rules(apps, problems)
    return problems


def forwards(apps, schema_editor):
    problems = run_all(apps)
    if problems:
        report = '\n  - '.join(problems)
        raise MappingError(
            'The data-cleaning migration found values it cannot map or rows that break the new rules. '
            'Nothing has been changed. Fix these rows and run `migrate` again:\n  - ' + report)


def backwards(apps, schema_editor):
    # Copy reference names back into the free-text columns.
    for holder_name, text_field, fk_field, _ref, _scoped in FIELD_MAP:
        Holder = apps.get_model('claim_handling', holder_name)
        for obj in Holder.objects.select_related(fk_field).exclude(**{f'{fk_field}__isnull': True}):
            setattr(obj, text_field, getattr(obj, fk_field).name)
            obj.save(update_fields=[text_field])


class Migration(migrations.Migration):

    dependencies = [
        ('claim_handling', '0029_reference_tables'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
