"""Claims data model.

Strictness lives in the database itself:
  * reference tables (branches, handlers, ...) instead of free text, with PROTECT;
  * enums for category / status / sub-status;
  * CheckConstraints, so admin, shell and bulk writes cannot break the rules;
  * generated TAT columns that can never be stale.
"""
import uuid

from django.conf import settings
from django.contrib.postgres.indexes import GinIndex
from django.db import models
from django.db.models import Case, DateField, F, Func, IntegerField, Q, Value, When
from django.db.models.functions import Lower
from django.utils import timezone

from .validations import validate_time


# ============================================================================
# Enums
# ============================================================================
class Category(models.TextChoices):
    MOTOR = 'Motor', 'Motor'
    NON_MOTOR = 'Non_Motor', 'Non-Motor'
    CREDIT_LIFE = 'Credit_Life', 'Credit Life'


class Status(models.TextChoices):
    PENDING = 'Pending', 'Pending'
    CLOSED = 'Closed', 'Closed'


class SubStatus(models.TextChoices):
    WITH_UNDERWRITER = 'Pending with underwriter', 'Pending with underwriter'
    WITH_CLIENT = 'Pending with client', 'Pending with client'
    PAID = 'Paid', 'Paid'
    REJECTED = 'Rejected', 'Rejected'


# The only valid sub-statuses for each status. Rendered into forms by the
# server (json_script); JS never keeps its own copy.
SUB_STATUS_BY_STATUS = {
    Status.PENDING: (SubStatus.WITH_UNDERWRITER, SubStatus.WITH_CLIENT),
    Status.CLOSED: (SubStatus.PAID, SubStatus.REJECTED),
}

# Backwards-compatible names used across the code base.
CATEGORY_CHOICES = Category.choices
CATEGORY_DISPLAY = {c.value: c.label for c in Category}

# Days-pending thresholds (one rule, used everywhere).
DAYS_WARNING = 10   # 11-15 days => amber
DAYS_DANGER = 15    # > 15 days  => red


# ============================================================================
# Reference tables
# ============================================================================
class ReferenceQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_active=True)


class ReferenceModel(models.Model):
    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True, help_text='Inactive values stay on old claims but '
                                                            'cannot be chosen for new or edited ones.')
    created_at = models.DateTimeField(auto_now_add=True)

    objects = ReferenceQuerySet.as_manager()

    class Meta:
        abstract = True
        ordering = ['name']

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.name = ' '.join((self.name or '').split())
        super().save(*args, **kwargs)


def _ci_unique(model_name, *extra):
    return models.UniqueConstraint(*[F(f) for f in extra], Lower('name'), name=f'{model_name}_name_ci_uniq')


class Branch(ReferenceModel):
    class Meta(ReferenceModel.Meta):
        verbose_name_plural = 'branches'
        constraints = [_ci_unique('branch')]


class Underwriter(ReferenceModel):
    class Meta(ReferenceModel.Meta):
        constraints = [_ci_unique('underwriter')]


class Handler(ReferenceModel):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name='handler_profile',
                                help_text='Portal user who works as this handler (for "My claims").')

    class Meta(ReferenceModel.Meta):
        constraints = [_ci_unique('handler')]


class MotorClass(ReferenceModel):
    class Meta(ReferenceModel.Meta):
        verbose_name_plural = 'motor classes'
        constraints = [_ci_unique('motorclass')]


class CoverType(ReferenceModel):
    class Meta(ReferenceModel.Meta):
        constraints = [_ci_unique('covertype')]


class ClaimTrigger(ReferenceModel):
    class Meta(ReferenceModel.Meta):
        constraints = [_ci_unique('claimtrigger')]


class Assessor(ReferenceModel):
    class Meta(ReferenceModel.Meta):
        constraints = [_ci_unique('assessor')]


class Circumstance(ReferenceModel):
    """Circumstances differ per category, so each row belongs to one category."""
    category = models.CharField(max_length=15, choices=Category.choices)

    class Meta(ReferenceModel.Meta):
        ordering = ['category', 'name']
        constraints = [_ci_unique('circumstance', 'category')]

    def __str__(self):
        return self.name


# Registry used by Settings -> Lists, the admin and the import.
REFERENCE_MODELS = {
    'branches': Branch,
    'handlers': Handler,
    'underwriters': Underwriter,
    'circumstances': Circumstance,
    'motor-classes': MotorClass,
    'cover-types': CoverType,
    'claim-triggers': ClaimTrigger,
    'assessors': Assessor,
}


# ============================================================================
# Claim
# ============================================================================
class DaysBetween(Func):
    """Whole days from `start` to `end` (both DateField expressions), as an integer."""
    output_field = IntegerField()
    arity = 2  # (end, start)

    def as_postgresql(self, compiler, connection, **extra_context):
        # date - date is an integer number of days in PostgreSQL
        return self.as_sql(compiler, connection, template='(%(expressions)s)', arg_joiner=' - ', **extra_context)

    def as_sqlite(self, compiler, connection, **extra_context):
        return self.as_sql(compiler, connection,
                           template='CAST(julianday(%(expressions)s) AS INTEGER)',
                           arg_joiner=') - julianday(', **extra_context)


class ClaimQuerySet(models.QuerySet):
    def with_days_pending(self):
        """Annotate `days_pending` for pending claims.

        "Today" is the local (Africa/Nairobi) date computed in Python, not the
        database's UTC `NOW()`, so the count is right between 00:00 and 03:00 EAT.
        A claim lodged today has days_pending == 0 (not None).
        """
        today = Value(timezone.localdate(), output_field=DateField())
        return self.annotate(
            days_pending=Case(
                When(status=Status.PENDING, intimation_date__isnull=False,
                     then=DaysBetween(today, F('intimation_date'))),
                default=Value(None),
                output_field=IntegerField(),
            )
        )

    def with_refs(self):
        return self.select_related('branch', 'handler', 'underwriter', 'circumstance')


class ActiveClaimManager(models.Manager.from_queryset(ClaimQuerySet)):  # type: ignore[misc]
    """Default manager: soft-deleted claims are invisible everywhere."""

    def get_queryset(self):
        return super().get_queryset().filter(deleted_at__isnull=True)


class AllClaimManager(models.Manager.from_queryset(ClaimQuerySet)):  # type: ignore[misc]
    pass


# Kept for code that still imports the old name.
ClaimManager = ActiveClaimManager



class Claim(models.Model):
    id = models.AutoField(primary_key=True)
    category = models.CharField(max_length=15, choices=Category.choices)
    intimation_date = models.DateField(validators=[validate_time])
    name_of_insured = models.CharField(max_length=50, db_index=True)
    date_of_loss = models.DateField(validators=[validate_time])
    documented = models.BooleanField(default=False)
    date_fully_documented = models.DateField(null=True, blank=True, validators=[validate_time])
    underwriter = models.ForeignKey(Underwriter, on_delete=models.PROTECT, related_name='claims')
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name='claims')
    handler = models.ForeignKey(Handler, on_delete=models.PROTECT, related_name='claims')
    status = models.CharField(max_length=50, choices=Status.choices)
    sub_status = models.CharField(max_length=50, choices=SubStatus.choices)
    notes = models.TextField(blank=True, default='')
    closure_date = models.DateField(null=True, blank=True, validators=[validate_time])
    # Turnaround times are computed by the database and can never be stale,
    # even after bulk_update() or a raw UPDATE.
    tat_cl = models.GeneratedField(expression=DaysBetween(F('closure_date'), F('intimation_date')),
                                   output_field=IntegerField(), db_persist=True)
    tat_dv = models.GeneratedField(expression=DaysBetween(F('date_dv_issued'), F('intimation_date')),
                                   output_field=IntegerField(), db_persist=True)

    # Cause of event (credit life uses it as "cause of event").
    circumstance = models.ForeignKey(Circumstance, on_delete=models.PROTECT, related_name='claims')
    # Loan amount for credit life.
    sum_insured = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True, default=0)
    date_dv_issued = models.DateField(null=True, blank=True, validators=[validate_time])
    dv_amount = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True, default=0)
    date_dv_returned = models.DateField(null=True, blank=True, validators=[validate_time])
    amount_paid = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True, default=0)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    # Soft delete: rows are never removed, only hidden.
    deleted_at = models.DateTimeField(null=True, blank=True)
    deleted_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')

    objects = ActiveClaimManager()
    all_objects = AllClaimManager()

    class Meta:
        base_manager_name = 'all_objects'
        indexes = [
            # Trigram index so `name_of_insured__icontains` searches don't scan the table.
            GinIndex(fields=['name_of_insured'], name='claim_insured_trgm_idx', opclasses=['gin_trgm_ops']),
            # Hot list queries.
            models.Index(fields=['status', 'category', 'intimation_date', 'id'], name='claim_st_cat_int_idx'),
            models.Index(fields=['status', 'sub_status'], name='claim_st_sub_idx'),
            models.Index(fields=['status', 'handler'], name='claim_st_handler_idx'),
            models.Index(fields=['status', 'branch'], name='claim_st_branch_idx'),
            # Most screens show pending, non-deleted claims only.
            models.Index(fields=['category', 'intimation_date', 'id'], name='claim_pend_cat_int_idx',
                         condition=Q(status='Pending', deleted_at__isnull=True)),
            models.Index(fields=['intimation_date', 'id'], name='claim_pend_int_idx',
                         condition=Q(status='Pending', deleted_at__isnull=True)),
            models.Index(fields=['closure_date'], name='claim_closed_date_idx', condition=Q(status='Closed')),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(category__in=Category.values), name='claim_category_valid'),
            models.CheckConstraint(
                condition=(Q(status=Status.PENDING, sub_status__isnull=False,
                             sub_status__in=[s.value for s in SUB_STATUS_BY_STATUS[Status.PENDING]])
                           | Q(status=Status.CLOSED, sub_status__isnull=False,
                               sub_status__in=[s.value for s in SUB_STATUS_BY_STATUS[Status.CLOSED]])),
                name='claim_sub_status_matches_status',
                violation_error_message='The sub-status is not valid for this status.'),
            models.CheckConstraint(
                condition=Q(status=Status.PENDING) | Q(closure_date__isnull=False),
                name='claim_closed_has_closure_date',
                violation_error_message='A closed claim must have a closure date.'),
            models.CheckConstraint(
                condition=Q(date_of_loss__lte=F('intimation_date')),
                name='claim_loss_not_after_intimation',
                violation_error_message='The date of loss cannot be after the intimation date.'),
            models.CheckConstraint(
                condition=Q(closure_date__isnull=True) | Q(closure_date__gte=F('intimation_date')),
                name='claim_closure_not_before_intimation',
                violation_error_message='The closure date cannot be before the intimation date.'),
            models.CheckConstraint(
                condition=Q(date_dv_issued__isnull=True) | Q(date_dv_issued__gte=F('intimation_date')),
                name='claim_dv_issued_not_before_intimation',
                violation_error_message='The DV issue date cannot be before the intimation date.'),
            models.CheckConstraint(
                condition=(Q(date_dv_returned__isnull=True) | Q(date_dv_issued__isnull=True)
                           | Q(date_dv_returned__gte=F('date_dv_issued'))),
                name='claim_dv_returned_not_before_issued',
                violation_error_message='The DV return date cannot be before the DV issue date.'),
            models.CheckConstraint(
                condition=Q(sum_insured__isnull=True) | Q(sum_insured__gte=0),
                name='claim_sum_insured_non_negative'),
            models.CheckConstraint(
                condition=Q(dv_amount__isnull=True) | Q(dv_amount__gte=0),
                name='claim_dv_amount_non_negative'),
            models.CheckConstraint(
                condition=Q(amount_paid__isnull=True) | Q(amount_paid__gte=0),
                name='claim_amount_paid_non_negative'),
        ]

    def __str__(self):
        return f"Claim {self.id} - {self.name_of_insured}"

    @property
    def category_label(self):
        return CATEGORY_DISPLAY.get(self.category, self.category)

    @property
    def is_deleted(self):
        return self.deleted_at is not None

    def get_days_pending(self):
        if hasattr(self, 'days_pending'):
            return self.days_pending
        if self.status != Status.PENDING or not self.intimation_date:
            return None
        return (timezone.localdate() - self.intimation_date).days

    @property
    def detail(self):
        related_name = DETAIL_RELATION.get(self.category, (None,))[0]
        if not related_name:
            return None
        try:
            return getattr(self, related_name)
        except models.ObjectDoesNotExist:
            return None


class MotorDetail(models.Model):
    claim = models.OneToOneField(Claim, on_delete=models.CASCADE,
                                 related_name='motor_details', primary_key=True)
    registration_number = models.CharField(max_length=15, db_index=True)
    motor_class = models.ForeignKey(MotorClass, on_delete=models.PROTECT, related_name='+')
    assessor = models.ForeignKey(Assessor, null=True, blank=True, on_delete=models.PROTECT, related_name='+')

    class Meta:
        indexes = [
            GinIndex(fields=['registration_number'], name='motor_reg_trgm_idx', opclasses=['gin_trgm_ops']),
        ]
        constraints = [
            models.CheckConstraint(condition=~Q(registration_number=''), name='motor_reg_not_blank'),
        ]

    def save(self, *args, **kwargs):
        if self.registration_number:
            self.registration_number = ''.join(self.registration_number.split()).upper()
        super().save(*args, **kwargs)


class Non_MotorDetail(models.Model):
    claim = models.OneToOneField(Claim, on_delete=models.CASCADE,
                                 primary_key=True, related_name='non_motor_details')
    cover_type = models.ForeignKey(CoverType, on_delete=models.PROTECT, related_name='+')


class Credit_LifeDetail(models.Model):
    claim = models.OneToOneField(Claim, on_delete=models.CASCADE, primary_key=True,
                                 related_name='credit_life_details')
    claim_trigger = models.ForeignKey(ClaimTrigger, on_delete=models.PROTECT, related_name='+')


# Category -> (related_name of the detail row, detail model)
DETAIL_RELATION = {
    Category.MOTOR: ('motor_details', MotorDetail),
    Category.NON_MOTOR: ('non_motor_details', Non_MotorDetail),
    Category.CREDIT_LIFE: ('credit_life_details', Credit_LifeDetail),
}


# ============================================================================
# Audit trail
# ============================================================================
class ClaimHistory(models.Model):
    class ActionType(models.TextChoices):
        CREATED = 'created', 'Created'
        UPDATED = 'updated', 'Updated'
        CLOSED = 'closed', 'Closed'
        REOPENED = 'reopened', 'Reopened'
        DELETED = 'deleted', 'Deleted'
        RESTORED = 'restored', 'Restored'
        IMPORTED = 'imported', 'Imported'

    claim = models.ForeignKey(Claim, on_delete=models.CASCADE, related_name='history')
    change_id = models.UUIDField(default=uuid.uuid4, db_index=True)  # groups one save
    action = models.CharField(max_length=20, choices=ActionType.choices)
    field = models.CharField(max_length=50, blank=True)
    field_label = models.CharField(max_length=80, blank=True)
    old_value = models.TextField(null=True, blank=True)
    new_value = models.TextField(null=True, blank=True)
    reason = models.TextField(blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name='+')
    user_display = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ['-created_at', '-id']
        verbose_name_plural = 'claim history'
        indexes = [models.Index(fields=['claim', '-created_at'], name='claimhist_claim_time_idx')]

    def __str__(self):
        return f'{self.claim_id} {self.action} {self.field}'


# ============================================================================
# Pre-aggregated reports
# ============================================================================
class ClaimMonthlySummary(models.Model):
    """Report facts per month x underwriter x category x branch.

    Each measure is bucketed by its own date:
      lodged_*  -> intimation month (claims lodged that month, by current state)
      closed_*  -> closure month
      dv_*      -> DV-issued month
    Rebuilt nightly and for the affected months whenever a claim is saved, so
    report pages read a few hundred rows instead of scanning every claim.
    """
    month = models.DateField()
    underwriter = models.ForeignKey(Underwriter, on_delete=models.CASCADE, related_name='+')
    category = models.CharField(max_length=15, choices=Category.choices)
    branch = models.ForeignKey(Branch, on_delete=models.CASCADE, related_name='+')

    lodged = models.IntegerField(default=0)
    lodged_pending = models.IntegerField(default=0)
    lodged_closed = models.IntegerField(default=0)
    lodged_paid = models.IntegerField(default=0)
    lodged_rejected = models.IntegerField(default=0)
    lodged_tat_dv_sum = models.BigIntegerField(default=0)    # closed claims with a TAT
    lodged_tat_dv_count = models.IntegerField(default=0)

    closed = models.IntegerField(default=0)
    closed_paid = models.IntegerField(default=0)
    closed_rejected = models.IntegerField(default=0)

    dv_issued = models.IntegerField(default=0)
    dv_tat_sum = models.BigIntegerField(default=0)
    dv_tat_count = models.IntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['month', 'underwriter', 'category', 'branch'],
                                               name='summary_bucket_uniq')]
        indexes = [models.Index(fields=['month'], name='summary_month_idx')]


# ============================================================================
# Background exports and Excel imports
# ============================================================================
class ExportJob(models.Model):
    class State(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        RUNNING = 'running', 'Running'
        DONE = 'done', 'Ready'
        FAILED = 'failed', 'Failed'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='export_jobs')
    query = models.JSONField(default=dict)
    state = models.CharField(max_length=10, choices=State.choices, default=State.QUEUED)
    row_count = models.IntegerField(null=True, blank=True)
    file_name = models.CharField(max_length=120, blank=True)
    file = models.FileField(upload_to='exports/', blank=True)
    error = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)


class ImportBatch(models.Model):
    class State(models.TextChoices):
        PREVIEW = 'preview', 'Awaiting confirmation'
        DONE = 'done', 'Imported'
        DISCARDED = 'discarded', 'Discarded'

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='import_batches')
    file_name = models.CharField(max_length=200)
    rows = models.JSONField(default=list)        # [{"row": 2, "data": {...}, "errors": {...}}]
    valid_count = models.IntegerField(default=0)
    error_count = models.IntegerField(default=0)
    state = models.CharField(max_length=10, choices=State.choices, default=State.PREVIEW)
    created_count = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
