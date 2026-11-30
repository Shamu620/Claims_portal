import datetime
import json
from decimal import Decimal, InvalidOperation
from functools import lru_cache

from django import template
from django.conf import settings
from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.utils.html import format_html
from django.utils.safestring import mark_safe

register = template.Library()

_JSON_ESCAPES = {ord('<'): '\\u003C', ord('>'): '\\u003E', ord('&'): '\\u0026'}


@register.simple_tag
def icon(name, cls='icon', label=''):
    """Inline reference to the SVG sprite. Decorative unless a label is given."""
    href = f"{static('core/icons/sprite.svg')}#i-{name}"
    if label:
        return format_html('<svg class="{}" role="img" aria-label="{}"><use href="{}"></use></svg>', cls, label, href)
    return format_html('<svg class="{}" aria-hidden="true" focusable="false"><use href="{}"></use></svg>', cls, href)


@lru_cache(maxsize=128)
def _asset_path(path, debug):
    """Minified build output (core/dist/...) in production when it exists."""
    if not debug:
        dist = f'core/dist/{path}'
        if finders.find(dist):
            return dist
    return f'core/{path}'


@register.simple_tag
def asset(path):
    return static(_asset_path(path, settings.DEBUG))


@register.filter
def to_json(value):
    """JSON for <script type="application/json"> blocks (never executed; CSP-safe)."""
    return mark_safe(json.dumps(value, default=str).translate(_JSON_ESCAPES))


@register.filter
def days_class(days):
    """One rule everywhere: <=10 green, 11-15 amber, >15 red."""
    if days is None or days == '':
        return 'days-closed'
    try:
        days = int(days)
    except (TypeError, ValueError):
        return 'days-closed'
    if days > 15:
        return 'days-over'
    if days > 10:
        return 'days-warn'
    return 'days-ok'


SUB_STATUS_TONE = {
    'Paid': 'success', 'Rejected': 'danger', 'Pending with underwriter': 'info', 'Pending with client': 'warning',
}
STATUS_TONE = {'Pending': 'warning', 'Closed': 'neutral'}
CATEGORY_SLUG = {'Motor': 'motor', 'Non_Motor': 'non-motor', 'Credit_Life': 'credit-life', 'Legal': 'legal'}
CATEGORY_LABEL = {'Motor': 'Motor', 'Non_Motor': 'Non-Motor', 'Credit_Life': 'Credit Life', 'Legal': 'Legal'}


@register.filter
def sub_status_tone(value):
    return SUB_STATUS_TONE.get(value, 'neutral')


@register.filter
def status_tone(value):
    return STATUS_TONE.get(value, 'neutral')


@register.filter
def cat_slug(value):
    return CATEGORY_SLUG.get(value, 'legal')


@register.filter
def cat_label(value):
    return CATEGORY_LABEL.get(value, value)


@register.filter
def money(value):
    if value is None or value == '':
        return ''
    try:
        return f'{Decimal(value):,.2f}'
    except (InvalidOperation, ValueError, TypeError):
        return value


@register.filter
def num(value):
    if value is None or value == '':
        return '–'
    try:
        if isinstance(value, float) and not value.is_integer():
            return f'{value:,.1f}'
        return f'{int(value):,}'
    except (TypeError, ValueError):
        return value


@register.filter
def get_item(mapping, key):
    try:
        return mapping.get(key)
    except AttributeError:
        return None


@register.filter
def isodate(value):
    if isinstance(value, datetime.datetime):
        return value.isoformat()
    if isinstance(value, datetime.date):
        return value.isoformat()
    return value or ''


@register.inclusion_tag('components/days_pill.html')
def days_pill(days, status='Pending'):
    return {'days': days, 'status': status}
