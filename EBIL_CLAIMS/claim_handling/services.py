"""Business logic for claims: the only code that writes Claim rows.

Views (JSON and HTML), the admin, the Excel import and the tests all call these
functions, so the rules (permissions, the status state machine, optimistic
concurrency, audit history, cache invalidation) cannot be bypassed through
another entry point.

State machine
-------------
    Pending -> Pending   edit                (Action.EDIT)
    Pending -> Closed    close               (Action.CLOSE; closure date + Paid/Rejected required)
    Closed  -> Closed    edit                (Action.EDIT)
    Closed  -> Pending   reopen              (Action.REOPEN, admins only, a reason is required;
                                              the closure date is cleared)
"""
import datetime
import decimal
import logging
import threading
import uuid

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from core.audit import display_name
from core.models import Notification
from core.permissions import DENIED_MESSAGES, Action, can

from . import queries
from .models import DETAIL_RELATION, Claim, ClaimHistory, Status
from .serializers import FIELD_LABELS, SERIALIZER_BY_CATEGORY, BaseClaimSerializer

logger = logging.getLogger(__name__)

CLAIM_FIELDS = ('name_of_insured', 'intimation_date', 'date_of_loss', 'documented', 'date_fully_documented',
                'underwriter', 'branch', 'handler', 'status', 'sub_status', 'notes', 'closure_date',
                'circumstance', 'sum_insured', 'date_dv_issued', 'dv_amount', 'date_dv_returned', 'amount_paid')
DETAIL_FIELDS = {
    'Motor': ('registration_number', 'motor_class', 'assessor'),
    'Non_Motor': ('cover_type',),
    'Credit_Life': ('claim_trigger',),
}


# ============================================================================
# Errors
# ============================================================================
class ServiceError(Exception):
    status_code = 400

    def __init__(self, message='', errors=None):
        super().__init__(message)
        self.message = message
        self.errors = errors or ({'error': message} if message else {})


class ValidationFailed(ServiceError):
    status_code = 400

    def __init__(self, errors):
        super().__init__('Please correct the highlighted fields.', errors)


class NotAllowed(ServiceError):
    status_code = 403


class NotFound(ServiceError):
    status_code = 404


class Conflict(ServiceError):
    status_code = 409


def _require(user, action):
    if not can(user, action):
        raise NotAllowed(DENIED_MESSAGES.get(action, 'Your account is not allowed to do this.'))


# ============================================================================
# Snapshots and history
# ============================================================================
def _display(value):
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'Yes' if value else 'No'
    if isinstance(value, (datetime.date, datetime.datetime)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return f'{value:.2f}'
    return str(value)


def snapshot(claim):
    """Field -> display string, including the category detail fields."""
    data = {name: _display(getattr(claim, name)) for name in CLAIM_FIELDS}
    detail = claim.detail
    for name in DETAIL_FIELDS.get(claim.category, ()):
        data[name] = _display(getattr(detail, name, None)) if detail is not None else ''
    return data


def _write_history(claim, user, action, before, after, reason='', change_id=None):
    change_id = change_id or uuid.uuid4()
    now = timezone.now()
    who = display_name(user)
    rows = []
    if action in (ClaimHistory.ActionType.CREATED, ClaimHistory.ActionType.IMPORTED,
                  ClaimHistory.ActionType.DELETED, ClaimHistory.ActionType.RESTORED):
        rows.append(ClaimHistory(claim=claim, change_id=change_id, action=action, reason=reason,
                                 user=user if getattr(user, 'is_authenticated', False) else None,
                                 user_display=who, created_at=now))
    for field, new in after.items():
        old = before.get(field, '')
        if old != new and before:
            rows.append(ClaimHistory(
                claim=claim, change_id=change_id, action=action, field=field,
                field_label=FIELD_LABELS.get(field, field), old_value=old, new_value=new, reason=reason,
                user=user if getattr(user, 'is_authenticated', False) else None, user_display=who, created_at=now))
    if rows:
        ClaimHistory.objects.bulk_create(rows)
    return len(rows)


def _months(*dates):
    return {d.replace(day=1) for d in dates if d}


def _claim_months(claim):
    return _months(claim.intimation_date, claim.closure_date, claim.date_dv_issued)


_pending = threading.local()


def _after_commit(months):
    """Refresh counts and report summaries after the transaction commits.

    Months from every save in the same transaction are merged into one buffer;
    the first commit callback drains it, so a bulk action or a 2,000-row import
    triggers ONE summary refresh instead of one per claim. Each save registers
    its own callback, so a rolled-back transaction can never leave the buffer
    stuck (at worst a later refresh covers a few extra months).
    """
    buffer = getattr(_pending, 'months', None)
    if buffer is None:
        buffer = _pending.months = set()
    buffer.update(months)

    def run():
        merged = getattr(_pending, 'months', None) or set()
        _pending.months = set()
        queries.invalidate_counts()
        if merged:
            from .tasks import refresh_report_summary
            try:
                refresh_report_summary.enqueue(sorted(m.isoformat() for m in merged))
            except Exception:  # the nightly rebuild will catch up
                logger.exception('Could not enqueue the report summary refresh')

    transaction.on_commit(run)


def _notify_assignment(claim, old_handler_id, user):
    handler = claim.handler
    if handler.pk == old_handler_id or handler.user_id is None:
        return
    if getattr(user, 'pk', None) == handler.user_id:
        return
    Notification.objects.create(
        user_id=handler.user_id, kind=Notification.Kind.ASSIGNED, claim_id=claim.pk,
        message=f'Claim #{claim.pk} ({claim.name_of_insured}) was assigned to you by {display_name(user)}.',
        url=f'/Home/claims/all/?open={claim.pk}',
    )


def _validate_model(claim, detail=None):
    """Run the model's own constraints in Python first, for friendly messages.
    The database constraints are still the final authority."""
    try:
        claim.validate_constraints()
    except DjangoValidationError as exc:
        raise ValidationFailed(BaseClaimSerializer.django_errors(exc))
    if detail is not None:
        try:
            detail.full_clean(exclude=['claim'])
        except DjangoValidationError as exc:
            related = DETAIL_RELATION[claim.category][0]
            raise ValidationFailed({related: BaseClaimSerializer.django_errors(exc)})


def _save_or_explain(obj, **kwargs):
    try:
        with transaction.atomic():
            obj.save(**kwargs)
    except IntegrityError as exc:
        logger.warning('Integrity error while saving %s: %s', obj, exc)
        raise ValidationFailed({'non_field_errors': ['The data breaks a database rule and was not saved. '
                                                     'Please check the dates, amounts and status.']})


# ============================================================================
# Create
# ============================================================================
def serializer_for(category):
    serializer_class = SERIALIZER_BY_CATEGORY.get(category)
    if serializer_class is None:
        raise ValidationFailed({'category': [f"Category '{category}' is not supported."]})
    return serializer_class


def validate_new_claim(data):
    """Validate without saving (used by the import preview). Returns (serializer, errors)."""
    if not isinstance(data, dict):
        return None, {'non_field_errors': ['Expected an object.']}
    serializer_class = SERIALIZER_BY_CATEGORY.get(data.get('category'))
    if serializer_class is None:
        return None, {'category': [f"Category '{data.get('category')}' is not supported."]}
    serializer = serializer_class(data=data)
    if not serializer.is_valid():
        return serializer, serializer.errors
    return serializer, None


def create_claim(data, user, action=ClaimHistory.ActionType.CREATED, check_permission=True):
    if check_permission:
        _require(user, Action.CREATE)
    serializer, errors = validate_new_claim(data)
    if errors:
        raise ValidationFailed(errors)
    attrs = dict(serializer.validated_data)
    if attrs.get('status') == Status.CLOSED and check_permission:
        _require(user, Action.CLOSE)
    related, detail_model = DETAIL_RELATION[attrs['category']]
    detail_data = attrs.pop(related)
    actor = user if getattr(user, 'is_authenticated', False) else None

    with transaction.atomic():
        claim = Claim(**attrs, created_by=actor, updated_by=actor)
        _validate_model(claim)
        _save_or_explain(claim)
        detail = detail_model(claim=claim, **detail_data)
        _validate_model(claim, detail)
        _save_or_explain(detail)
        setattr(claim, related, detail)
        _write_history(claim, user, action, {}, {})
        if claim.handler.user_id and claim.handler.user_id != getattr(user, 'pk', None):
            _notify_assignment(claim, None, user)
        _after_commit(_claim_months(claim))
    logger.info('Claim %s created', claim.pk, extra={'claim_id': claim.pk})
    return claim


# ============================================================================
# Update (edit / close / reopen)
# ============================================================================
def parse_client_timestamp(value):
    if not value or not isinstance(value, str):
        return None
    parsed = parse_datetime(value.strip())
    if parsed is None:
        return None
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed)
    return parsed


def update_claim(claim_id, data, user, expected_updated_at=None, reason=''):
    """Partial update. `expected_updated_at` (ISO string) enables optimistic
    concurrency: if someone else saved first, Conflict (409) is raised."""
    _require(user, Action.EDIT)
    if not isinstance(data, dict):
        raise ValidationFailed({'non_field_errors': ['Expected an object.']})
    data = {k: v for k, v in data.items() if k not in ('expected_updated_at', 'reason')}
    reason = (reason or '').strip()

    with transaction.atomic():
        claim = (Claim.objects.select_for_update().filter(pk=claim_id).first())
        if claim is None:
            raise NotFound(f'Claim no. {claim_id} was not found.')

        if expected_updated_at:
            expected = parse_client_timestamp(expected_updated_at)
            if expected is None:
                raise ValidationFailed({'error': 'Invalid expected_updated_at value.'})
            if abs((claim.updated_at - expected).total_seconds()) > 0.001:
                raise Conflict('This claim was changed by another user after you opened it. '
                               'Reload the latest version and try again.')

        serializer_class = serializer_for(claim.category)
        serializer = serializer_class(instance=claim, data=data, partial=True)
        if not serializer.is_valid():
            raise ValidationFailed(serializer.errors)
        attrs = dict(serializer.validated_data)
        attrs.pop('category', None)  # immutable after creation

        old_status = claim.status
        new_status = attrs.get('status', old_status)
        history_action = ClaimHistory.ActionType.UPDATED
        if old_status == Status.PENDING and new_status == Status.CLOSED:
            _require(user, Action.CLOSE)
            history_action = ClaimHistory.ActionType.CLOSED
        elif old_status == Status.CLOSED and new_status == Status.PENDING:
            _require(user, Action.REOPEN)
            if not reason:
                raise ValidationFailed({'reason': ['Please give a reason for reopening this claim.']})
            history_action = ClaimHistory.ActionType.REOPENED
            attrs.setdefault('closure_date', None)

        before = snapshot(claim)
        old_months = _claim_months(claim)
        old_handler_id = claim.handler_id

        related, detail_model = DETAIL_RELATION[claim.category]
        detail_data = attrs.pop(related, None)
        for key, value in attrs.items():
            setattr(claim, key, value)
        detail = None
        if detail_data:
            detail = serializer.detail_instance_for(claim)
            for key, value in detail_data.items():
                setattr(detail, key, value)

        after = snapshot(claim)
        if detail is not None:
            for name in DETAIL_FIELDS.get(claim.category, ()):
                after[name] = _display(getattr(detail, name, None))
        if after == before:
            return claim  # nothing changed: no save, no history, updated_at untouched

        claim.updated_by = user if getattr(user, 'is_authenticated', False) else None
        _validate_model(claim, detail)
        _save_or_explain(claim)
        if detail is not None:
            _save_or_explain(detail)
            setattr(claim, related, detail)
        _write_history(claim, user, history_action, before, after, reason=reason)
        _notify_assignment(claim, old_handler_id, user)
        _after_commit(old_months | _claim_months(claim))
    claim.refresh_from_db(fields=['tat_cl', 'tat_dv', 'updated_at'])
    logger.info('Claim %s %s', claim.pk, history_action, extra={'claim_id': claim.pk})
    return claim


def close_claim(claim_id, user, sub_status, closure_date, expected_updated_at=None, **extra):
    _require(user, Action.CLOSE)
    data = {'status': Status.CLOSED, 'sub_status': sub_status, 'closure_date': closure_date, **extra}
    return update_claim(claim_id, data, user, expected_updated_at)


def reopen_claim(claim_id, user, reason, sub_status, expected_updated_at=None):
    _require(user, Action.REOPEN)
    data = {'status': Status.PENDING, 'sub_status': sub_status, 'closure_date': None}
    return update_claim(claim_id, data, user, expected_updated_at, reason=reason)


# ============================================================================
# Bulk actions (admins)
# ============================================================================
MAX_BULK = 500


def _bulk(claim_ids, user, data, reason=''):
    _require(user, Action.BULK)
    ids = sorted({int(i) for i in claim_ids if str(i).isdigit()})
    if not ids:
        raise ValidationFailed({'error': 'Select at least one claim.'})
    if len(ids) > MAX_BULK:
        raise ValidationFailed({'error': f'At most {MAX_BULK} claims at a time.'})
    updated, failed = 0, []
    with transaction.atomic():  # all or nothing
        for claim_id in ids:
            try:
                update_claim(claim_id, data, user, reason=reason)
                updated += 1
            except ServiceError as exc:
                failed.append({'id': claim_id, 'errors': exc.errors})
        if failed:
            transaction.set_rollback(True)
            return 0, failed
    return updated, []


def bulk_assign_handler(claim_ids, handler_name, user):
    return _bulk(claim_ids, user, {'handler': handler_name})


def bulk_change_sub_status(claim_ids, sub_status, user):
    return _bulk(claim_ids, user, {'sub_status': sub_status})


# ============================================================================
# Soft delete / restore
# ============================================================================
def soft_delete_claim(claim_id, user, reason=''):
    _require(user, Action.DELETE)
    with transaction.atomic():
        claim = Claim.objects.select_for_update().filter(pk=claim_id).first()
        if claim is None:
            raise NotFound(f'Claim no. {claim_id} was not found.')
        claim.deleted_at = timezone.now()
        claim.deleted_by = user if getattr(user, 'is_authenticated', False) else None
        claim.save(update_fields=['deleted_at', 'deleted_by', 'updated_at'])
        _write_history(claim, user, ClaimHistory.ActionType.DELETED, {}, {}, reason=(reason or '').strip())
        _after_commit(_claim_months(claim))
    return claim


def restore_claim(claim_id, user):
    _require(user, Action.DELETE)
    with transaction.atomic():
        claim = Claim.all_objects.select_for_update().filter(pk=claim_id, deleted_at__isnull=False).first()
        if claim is None:
            raise NotFound(f'Deleted claim no. {claim_id} was not found.')
        claim.deleted_at = None
        claim.deleted_by = None
        claim.save(update_fields=['deleted_at', 'deleted_by', 'updated_at'])
        _write_history(claim, user, ClaimHistory.ActionType.RESTORED, {}, {})
        _after_commit(_claim_months(claim))
    return claim


# ============================================================================
# Duplicates
# ============================================================================
def possible_duplicates(category=None, registration_number=None, name_of_insured=None, date_of_loss=None,
                        exclude_id=None, limit=5):
    """Pending claims that look like the one being entered (soft warning only)."""
    conditions = Q()
    reg = ''.join((registration_number or '').split()).upper()
    if reg:
        conditions |= Q(motor_details__registration_number=reg)
    name = ' '.join((name_of_insured or '').split())
    if name and date_of_loss:
        conditions |= Q(name_of_insured__iexact=name, date_of_loss=date_of_loss)
    if not conditions:
        return []
    qs = Claim.objects.filter(conditions, status=Status.PENDING)
    if exclude_id:
        qs = qs.exclude(pk=exclude_id)
    return list(qs.select_related('handler').order_by('-intimation_date')[:limit])
