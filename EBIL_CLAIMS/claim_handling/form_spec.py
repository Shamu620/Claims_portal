"""One shared form definition for every category (replaces three copied forms).

The HTML forms (edit drawer, new-claim form) are rendered from these specs and
posted back through services.py, where serializers.py is the only validator.
Options come from the reference tables, never from template literals.
"""
import datetime
from dataclasses import dataclass

from django.utils import timezone

from .models import (
    SUB_STATUS_BY_STATUS,
    Assessor,
    Branch,
    Category,
    Circumstance,
    ClaimTrigger,
    CoverType,
    Handler,
    MotorClass,
    Status,
    Underwriter,
)
from .serializers import FIELD_LABELS


@dataclass(frozen=True)
class FieldSpec:
    name: str
    kind: str = 'text'        # text | date | money | select | list | checkbox | textarea | readonly
    required: bool = False
    detail: bool = False      # lives on the category detail row
    source: str = ''          # options source key
    span: int = 1
    hint: str = ''
    maxlength: int = 0

    @property
    def label(self):
        return FIELD_LABELS.get(self.name, self.name.replace('_', ' ').capitalize())


DETAIL_SPECS = {
    Category.MOTOR: (
        FieldSpec('registration_number', 'text', True, True, maxlength=15, hint='Saved in capitals, without spaces.'),
        FieldSpec('motor_class', 'select', True, True, 'motor_class'),
        FieldSpec('assessor', 'list', False, True, 'assessor'),
    ),
    Category.NON_MOTOR: (FieldSpec('cover_type', 'list', True, True, 'cover_type'),),
    Category.CREDIT_LIFE: (FieldSpec('claim_trigger', 'select', True, True, 'claim_trigger'),),
}

SECTIONS = (
    ('Claim', 'user', (
        FieldSpec('name_of_insured', 'text', True, span=2, maxlength=50),
        FieldSpec('circumstance', 'list', True, source='circumstance', span=2),
        FieldSpec('status', 'select', True, source='status'),
        FieldSpec('sub_status', 'select', True, source='sub_status'),
        FieldSpec('handler', 'select', True, source='handler'),
        FieldSpec('branch', 'list', True, source='branch'),
        FieldSpec('underwriter', 'list', True, source='underwriter', span=2),
    )),
    ('Dates', 'calendar', (
        FieldSpec('intimation_date', 'date', True),
        FieldSpec('date_of_loss', 'date', True),
        FieldSpec('documented', 'checkbox'),
        FieldSpec('date_fully_documented', 'date'),
        FieldSpec('closure_date', 'date', hint='Required when the claim is closed.'),
    )),
    ('Financials', 'percent', (
        FieldSpec('sum_insured', 'money', hint='Loan amount for credit life.'),
        FieldSpec('dv_amount', 'money'),
        FieldSpec('date_dv_issued', 'date'),
        FieldSpec('date_dv_returned', 'date'),
        FieldSpec('amount_paid', 'money'),
    )),
    ('Category details', 'layers', ()),   # filled per category
    ('Notes', 'pencil', (FieldSpec('notes', 'textarea', span=2, maxlength=5000),)),
)

ALL_SPECS = {s.name: s for _, _, specs in SECTIONS for s in specs}
for _specs in DETAIL_SPECS.values():
    for _s in _specs:
        ALL_SPECS[_s.name] = _s


def sections_for(category):
    out = []
    for title, icon, specs in SECTIONS:
        if title == 'Category details':
            specs = DETAIL_SPECS.get(category, ())
            if not specs:
                continue
        out.append({'title': title, 'icon': icon, 'fields': specs})
    return out


def _names(model, include=None, **filters):
    names = list(model.objects.active().filter(**filters).values_list('name', flat=True))
    if include and include not in names:
        names.append(include)  # keep a legacy/inactive value visible on its own claim
    return names


def options_for(category, current=None):
    """Option lists for one form, from the reference tables."""
    current = current or {}
    return {
        'branch': _names(Branch, current.get('branch')),
        'underwriter': _names(Underwriter, current.get('underwriter')),
        'handler': _names(Handler, current.get('handler')),
        'circumstance': _names(Circumstance, current.get('circumstance'), category=category),
        'motor_class': _names(MotorClass, current.get('motor_class')),
        'assessor': _names(Assessor, current.get('assessor')),
        'cover_type': _names(CoverType, current.get('cover_type')),
        'claim_trigger': _names(ClaimTrigger, current.get('claim_trigger')),
        'status': [s.value for s in Status],
        'sub_status': [s.value for s in SUB_STATUS_BY_STATUS[Status(current.get('status') or Status.PENDING)]],
    }


def sub_status_map():
    """Rendered with json_script; JS uses it to sync the sub-status select."""
    return {status.value: [s.value for s in subs] for status, subs in SUB_STATUS_BY_STATUS.items()}


def values_from_claim(claim):
    values = {}
    for name in ALL_SPECS:
        spec = ALL_SPECS[name]
        obj = claim.detail if spec.detail else claim
        value = getattr(obj, name, None) if obj is not None else None
        if hasattr(value, 'name'):
            value = value.name
        elif isinstance(value, datetime.date):
            value = value.isoformat()
        elif value is None:
            value = ''
        values[name] = value
    return values


def default_values(user, category):
    """Smart defaults for a new claim."""
    values = {name: '' for name in ALL_SPECS}
    values.update({'intimation_date': timezone.localdate().isoformat(), 'status': Status.PENDING,
                   'documented': False, 'sum_insured': ''})
    handler = getattr(user, 'handler_profile', None) if hasattr(user, 'handler_profile') else None
    try:
        if handler is not None and handler.is_active:
            values['handler'] = handler.name
    except Exception:
        pass
    details = getattr(user, 'more_user_details', None) if hasattr(user, 'more_user_details') else None
    if details is not None and details.branch_id and details.branch.is_active:
        values['branch'] = details.branch.name
    return values


def payload_from_post(post, category):
    """Turn posted form fields into the API payload shape (nested detail)."""
    payload, detail = {}, {}
    for name, spec in ALL_SPECS.items():
        if spec.detail and spec not in DETAIL_SPECS.get(category, ()):
            continue
        if spec.kind == 'checkbox':
            if f'_present_{name}' not in post and name not in post:
                continue
            value = post.get(name) in ('on', 'true', '1', 'yes')
        else:
            if name not in post:
                continue
            value = ' '.join(post.get(name, '').split()) if spec.kind != 'textarea' else post.get(name, '').strip()
            if spec.kind == 'money':
                value = value.replace(',', '')
        (detail if spec.detail else payload)[name] = value
    if detail:
        payload[{Category.MOTOR: 'motor_details', Category.NON_MOTOR: 'non_motor_details',
                 Category.CREDIT_LIFE: 'credit_life_details'}[category]] = detail
    payload['category'] = category
    return payload


def flatten_errors(errors):
    """DRF error dict (possibly nested) -> {field: 'message'} plus a list of general errors."""
    fields, general = {}, []

    def walk(obj):
        if isinstance(obj, dict):
            for key, value in obj.items():
                if isinstance(value, dict):
                    walk(value)
                elif key in ('non_field_errors', 'error', 'detail', '__all__'):
                    general.extend(value if isinstance(value, list) else [value])
                else:
                    fields[key] = ' '.join(str(v) for v in value) if isinstance(value, list) else str(value)
        elif isinstance(obj, list):
            general.extend(str(v) for v in obj)
    walk(errors)
    unknown = [f'{FIELD_LABELS.get(k, k)}: {v}' for k, v in fields.items() if k not in ALL_SPECS and k != 'reason']
    return fields, [str(g) for g in general] + unknown
