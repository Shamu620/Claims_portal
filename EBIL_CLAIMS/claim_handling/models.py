from django.contrib.postgres.indexes import GinIndex
from django.db import models
from django.db.models import Case, DateField, F, Func, IntegerField, Value, When
from django.utils import timezone

from .validations import validate_time

CATEGORY_CHOICES = [
    ('Motor', 'Motor'),
    ('Non_Motor', 'Non Motor'),
    ('Credit_Life', 'Credit Life'),
]

CATEGORY_DISPLAY = {
    'Motor': 'Motor',
    'Non_Motor': 'Non-Motor',
    'Credit_Life': 'Credit Life',
}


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
                When(
                    status='Pending',
                    intimation_date__isnull=False,
                    then=DaysBetween(today, F('intimation_date')),
                ),
                default=Value(None),
                output_field=IntegerField(),
            )
        )


class ClaimManager(models.Manager.from_queryset(ClaimQuerySet)):
    pass


class Claim(models.Model):
    id = models.AutoField(primary_key=True)
    category = models.CharField(null=False, blank=False, choices=CATEGORY_CHOICES, max_length=15)
    intimation_date = models.DateField(null=False, blank=False, validators=[validate_time])
    name_of_insured = models.CharField(null=False, blank=False, max_length=50, db_index=True)
    date_of_loss = models.DateField(null=False, blank=False, validators=[validate_time])
    documented = models.BooleanField(null=False, blank=False, default=False)
    date_fully_documented = models.DateField(null=True, blank=True, validators=[validate_time])
    underwriter = models.CharField(max_length=50, null=False, blank=False, db_index=True)
    branch = models.CharField(max_length=50, null=False, blank=False, db_index=True)
    handler = models.CharField(max_length=50, null=False, blank=False, db_index=True)
    status = models.CharField(max_length=50, null=False, blank=False, db_index=True)
    sub_status = models.CharField(max_length=50, db_index=True, null=True, blank=True)
    notes = models.TextField(null=True, blank=True, default='')
    closure_date = models.DateField(null=True, blank=True, validators=[validate_time])
    tat_cl = models.IntegerField(null=True, blank=True)
    tat_dv = models.IntegerField(null=True, blank=True)

    # Cause of event (credit life uses it as "cause of event"). Required: there is
    # no placeholder default any more, so missing values are rejected instead of
    # silently stored as test data.
    circumstance = models.CharField(max_length=50, null=False, blank=False)
    sum_insured = models.DecimalField(max_digits=15, decimal_places=2, null=True, default=0.00)  # loan amount for credit life
    date_dv_issued = models.DateField(null=True, blank=True, validators=[validate_time])
    dv_amount = models.DecimalField(max_digits=15, decimal_places=2, null=True, default=0.00)
    date_dv_returned = models.DateField(null=True, blank=True, validators=[validate_time])
    amount_paid = models.DecimalField(max_digits=15, decimal_places=2, null=True, default=0.00)

    created_at = models.DateTimeField(auto_now_add=True, null=False, blank=False)
    updated_at = models.DateTimeField(auto_now=True, null=False, blank=False)

    objects = ClaimManager()

    class Meta:
        indexes = [
            # Trigram index so `name_of_insured__icontains` searches don't scan the table.
            # Declared here so makemigrations no longer drops it.
            GinIndex(fields=['name_of_insured'], name='claim_insured_trgm_idx', opclasses=['gin_trgm_ops']),
        ]

    def __str__(self):
        return f"Claim {self.id} - {self.name_of_insured}"

    def compute_tats(self):
        """Recompute the turnaround times. Cleared dates clear the TAT too."""
        if self.closure_date and self.intimation_date:
            self.tat_cl = (self.closure_date - self.intimation_date).days
        else:
            self.tat_cl = None
        if self.date_dv_issued and self.intimation_date:
            self.tat_dv = (self.date_dv_issued - self.intimation_date).days
        else:
            self.tat_dv = None

    def save(self, *args, **kwargs):
        self.compute_tats()
        update_fields = kwargs.get('update_fields')
        if update_fields is not None:
            kwargs['update_fields'] = set(update_fields) | {'tat_cl', 'tat_dv'}
        super().save(*args, **kwargs)


class MotorDetail(models.Model):
    claim = models.OneToOneField(Claim, on_delete=models.CASCADE,
                                 related_name='motor_details', primary_key=True)
    registration_number = models.CharField(max_length=15, null=False, blank=False, db_index=True)
    motor_class = models.CharField(max_length=50, null=False, blank=False)
    assessor = models.CharField(max_length=50, null=True, blank=True, db_index=True)

    class Meta:
        indexes = [
            GinIndex(fields=['registration_number'], name='motor_reg_trgm_idx', opclasses=['gin_trgm_ops']),
        ]

    def save(self, *args, **kwargs):
        if self.registration_number:
            self.registration_number = self.registration_number.strip().upper()
        super().save(*args, **kwargs)


class Non_MotorDetail(models.Model):
    claim = models.OneToOneField(Claim, on_delete=models.CASCADE,
                                 primary_key=True, related_name='non_motor_details')
    cover_type = models.CharField(max_length=50, null=False, blank=False)


class Credit_LifeDetail(models.Model):
    claim = models.OneToOneField(Claim, on_delete=models.CASCADE, primary_key=True,
                                 related_name='credit_life_details')
    claim_trigger = models.CharField(max_length=50, null=False, blank=False)


# Category -> (related_name of the detail row, detail model)
DETAIL_RELATION = {
    'Motor': ('motor_details', MotorDetail),
    'Non_Motor': ('non_motor_details', Non_MotorDetail),
    'Credit_Life': ('credit_life_details', Credit_LifeDetail),
}
