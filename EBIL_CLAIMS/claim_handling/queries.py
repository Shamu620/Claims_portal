"""Read-side helpers: claim list queries, keyset pagination and cached counts.

All list filters come from the URL query string, so a filtered view can be
bookmarked, shared, refreshed and exported ("what I see is what I download").
"""
import base64
import datetime
import hashlib
import json
import logging
from dataclasses import dataclass, field

from django.core.cache import cache
from django.db import connection
from django.db.models import Count, F, Q

from .models import DAYS_DANGER, DAYS_WARNING, Category, Claim, Status, SubStatus

logger = logging.getLogger(__name__)

COUNTS_CACHE_KEY = 'claims:pending-counts:v2'
COUNTS_TTL = 45          # seconds
FILTERED_COUNT_TTL = 30  # seconds
ESTIMATE_THRESHOLD = 50_000

PAGE_SIZES = (25, 50, 100, 200)
DEFAULT_PAGE_SIZE = 50


# ============================================================================
# Category counts (sidebar badges, dashboard)
# ============================================================================
def pending_category_counts():
    counts = cache.get(COUNTS_CACHE_KEY)
    if counts is None:
        agg = Claim.objects.filter(status=Status.PENDING).aggregate(
            total=Count('id'),
            motor=Count('id', filter=Q(category=Category.MOTOR)),
            non_motor=Count('id', filter=Q(category=Category.NON_MOTOR)),
            credit_life=Count('id', filter=Q(category=Category.CREDIT_LIFE)),
        )
        counts = {'all': agg['total'], 'motor': agg['motor'], 'non-motor': agg['non_motor'],
                  'credit-life': agg['credit_life'], 'legal': 0}
        cache.set(COUNTS_CACHE_KEY, counts, COUNTS_TTL)
    return counts


def invalidate_counts():
    cache.delete(COUNTS_CACHE_KEY)
    try:
        cache.incr('claims:count-generation')
    except ValueError:
        cache.set('claims:count-generation', 1, None)


def _count_generation():
    return cache.get('claims:count-generation') or 0


def estimated_total_claims():
    """Postgres planner estimate of the table size (instant, approximate)."""
    if connection.vendor != 'postgresql':
        return None
    with connection.cursor() as cursor:
        cursor.execute("SELECT reltuples::bigint FROM pg_class WHERE oid = 'claim_handling_claim'::regclass")
        row = cursor.fetchone()
    return int(row[0]) if row and row[0] and row[0] > 0 else None


# ============================================================================
# List views (one configuration per category instead of three copied pages)
# ============================================================================
@dataclass(frozen=True)
class Column:
    key: str
    label: str
    source: str            # values() path
    sort: str | None = None
    kind: str = 'text'     # text | date | number | money | days | bool | badge-sub | badge-status | badge-cat
    align: str = 'left'


COLUMNS = {c.key: c for c in [
    Column('id', 'Claim ID', 'id', 'id', 'number', 'right'),
    Column('name_of_insured', 'Insured', 'name_of_insured', 'name_of_insured'),
    Column('category', 'Category', 'category', 'category', 'badge-cat'),
    Column('registration_number', 'Reg. no.', 'motor_details__registration_number',
           'motor_details__registration_number'),
    Column('motor_class', 'Class', 'motor_details__motor_class__name'),
    Column('cover_type', 'Cover type', 'non_motor_details__cover_type__name'),
    Column('claim_trigger', 'Claim trigger', 'credit_life_details__claim_trigger__name'),
    Column('circumstance', 'Circumstance', 'circumstance__name', 'circumstance__name'),
    Column('intimation_date', 'Intimation', 'intimation_date', 'intimation_date', 'date'),
    Column('date_of_loss', 'Date of loss', 'date_of_loss', 'date_of_loss', 'date'),
    Column('days_pending', 'Days pending', 'days_pending', 'days_pending', 'days', 'right'),
    Column('handler', 'Handler', 'handler__name', 'handler__name'),
    Column('underwriter', 'Underwriter', 'underwriter__name', 'underwriter__name'),
    Column('branch', 'Branch', 'branch__name', 'branch__name'),
    Column('documented', 'Documented', 'documented', None, 'bool'),
    Column('date_fully_documented', 'Date documented', 'date_fully_documented', 'date_fully_documented', 'date'),
    Column('status', 'Status', 'status', 'status', 'badge-status'),
    Column('sub_status', 'Sub-status', 'sub_status', 'sub_status', 'badge-sub'),
    Column('sum_insured', 'Sum insured', 'sum_insured', 'sum_insured', 'money', 'right'),
    Column('closure_date', 'Closure date', 'closure_date', 'closure_date', 'date'),
    Column('amount_paid', 'Amount paid', 'amount_paid', 'amount_paid', 'money', 'right'),
]}

# Sort keys that never contain NULLs can use keyset ("seek") pagination.
KEYSET_SORTS = {'id', 'name_of_insured', 'category', 'intimation_date', 'date_of_loss', 'days_pending', 'status',
                'sub_status', 'handler__name', 'underwriter__name', 'branch__name', 'circumstance__name'}


@dataclass(frozen=True)
class ListConfig:
    slug: str
    title: str
    category: str | None
    columns: tuple            # default visible columns
    optional: tuple = ()      # can be switched on in the column chooser
    search_reg: bool = False
    icon: str = 'layers'

    @property
    def all_columns(self):
        return self.columns + tuple(c for c in self.optional if c not in self.columns)


_COMMON_OPTIONAL = ('id', 'status', 'closure_date', 'amount_paid', 'sum_insured', 'date_fully_documented',
                    'documented', 'circumstance', 'date_of_loss')

LISTS = {
    'all': ListConfig('all', 'All claims', None,
                      ('name_of_insured', 'category', 'underwriter', 'intimation_date', 'days_pending', 'handler',
                       'sub_status', 'branch', 'sum_insured'),
                      _COMMON_OPTIONAL + ('registration_number',), search_reg=True, icon='layers'),
    'motor': ListConfig('motor', 'Motor', Category.MOTOR,
                        ('name_of_insured', 'registration_number', 'motor_class', 'circumstance', 'intimation_date',
                         'handler', 'days_pending', 'underwriter', 'documented', 'sub_status', 'branch'),
                        _COMMON_OPTIONAL, search_reg=True, icon='car'),
    'non-motor': ListConfig('non-motor', 'Non-Motor', Category.NON_MOTOR,
                            ('name_of_insured', 'cover_type', 'circumstance', 'intimation_date', 'handler',
                             'days_pending', 'underwriter', 'documented', 'sub_status', 'branch', 'sum_insured'),
                            _COMMON_OPTIONAL, icon='building'),
    'credit-life': ListConfig('credit-life', 'Credit Life', Category.CREDIT_LIFE,
                              ('name_of_insured', 'claim_trigger', 'circumstance', 'intimation_date', 'handler',
                               'days_pending', 'underwriter', 'documented', 'sub_status', 'branch', 'sum_insured'),
                              _COMMON_OPTIONAL, icon='shield'),
}
CATEGORY_SLUG = {Category.MOTOR: 'motor', Category.NON_MOTOR: 'non-motor', Category.CREDIT_LIFE: 'credit-life'}


class ListParamsError(ValueError):
    pass


def _parse_date(value):
    try:
        return datetime.date.fromisoformat(value) if value else None
    except ValueError:
        return None


@dataclass
class ListParams:
    """Parsed, validated list filters (from request.GET)."""
    status: str = 'Pending'      # Pending | Closed | all
    category: str = ''
    handler: str = ''
    branch: str = ''
    underwriter: str = ''
    sub_status: str = ''
    q: str = ''
    date_from: datetime.date | None = None
    date_to: datetime.date | None = None
    age: str = ''                # '' | ok | warn | over
    mine: bool = False
    sort: str = '-days_pending'
    page_size: int = DEFAULT_PAGE_SIZE
    after: str = ''
    before: str = ''
    offset: int = 0
    extra: dict = field(default_factory=dict)

    FILTER_KEYS = ('status', 'category', 'handler', 'branch', 'underwriter', 'sub_status', 'q', 'date_from',
                   'date_to', 'age', 'mine')

    @classmethod
    def from_request(cls, get, config=None, default_status='Pending', default_page_size=None):
        p = cls()
        status = (get.get('status') or default_status).strip()
        p.status = status if status in ('Pending', 'Closed', 'all') else default_status
        category = (get.get('category') or '').strip()
        p.category = category if category in Category.values else ''
        if config is not None and config.category:
            p.category = config.category
        for key in ('handler', 'branch', 'underwriter'):
            setattr(p, key, (get.get(key) or '').strip()[:100])
        sub = (get.get('sub_status') or '').strip()
        p.sub_status = sub if sub in SubStatus.values else ''
        p.q = ' '.join((get.get('q') or '').split())[:100]
        p.date_from = _parse_date(get.get('date_from'))
        p.date_to = _parse_date(get.get('date_to'))
        age = (get.get('age') or '').strip()
        p.age = age if age in ('ok', 'warn', 'over') else ''
        p.mine = get.get('mine') in ('1', 'true', 'on')
        allowed_sorts = {COLUMNS[k].sort for k in (config.all_columns if config else COLUMNS) if COLUMNS[k].sort}
        sort = (get.get('sort') or '').strip()
        bare = sort.lstrip('-')
        p.sort = sort if bare in allowed_sorts else '-days_pending'
        if p.status == 'Closed' and p.sort.lstrip('-') == 'days_pending':
            p.sort = '-closure_date'
        try:
            size = int(get.get('page_size') or default_page_size or DEFAULT_PAGE_SIZE)
        except ValueError:
            size = DEFAULT_PAGE_SIZE
        p.page_size = size if size in PAGE_SIZES else DEFAULT_PAGE_SIZE
        p.after = (get.get('after') or '')[:300]
        p.before = (get.get('before') or '')[:300]
        try:
            p.offset = max(int(get.get('offset') or 0), 0)
        except ValueError:
            p.offset = 0
        return p

    def filter_dict(self):
        out = {}
        for key in self.FILTER_KEYS:
            value = getattr(self, key)
            if key == 'status':
                out[key] = value
            elif key == 'mine':
                if value:
                    out[key] = '1'
            elif isinstance(value, datetime.date):
                out[key] = value.isoformat()
            elif value:
                out[key] = value
        return out

    @property
    def active_filters(self):
        """Filters other than the default status, for the chip bar."""
        return {k: v for k, v in self.filter_dict().items() if not (k == 'status' and v == 'Pending')}


def filtered_queryset(params, user=None):
    qs = Claim.objects.all()
    if params.status in ('Pending', 'Closed'):
        qs = qs.filter(status=params.status)
    if params.category:
        qs = qs.filter(category=params.category)
    if params.handler:
        qs = qs.filter(handler__name=params.handler)
    if params.branch:
        qs = qs.filter(branch__name=params.branch)
    if params.underwriter:
        qs = qs.filter(underwriter__name=params.underwriter)
    if params.sub_status:
        qs = qs.filter(sub_status=params.sub_status)
    if params.date_from:
        qs = qs.filter(intimation_date__gte=params.date_from)
    if params.date_to:
        qs = qs.filter(intimation_date__lte=params.date_to)
    if params.age:
        from django.utils import timezone
        today = timezone.localdate()
        warn_cut = today - datetime.timedelta(days=DAYS_WARNING)
        over_cut = today - datetime.timedelta(days=DAYS_DANGER)
        qs = qs.filter(status=Status.PENDING)
        if params.age == 'ok':
            qs = qs.filter(intimation_date__gte=warn_cut)
        elif params.age == 'warn':
            qs = qs.filter(intimation_date__lt=warn_cut, intimation_date__gte=over_cut)
        else:
            qs = qs.filter(intimation_date__lt=over_cut)
    if params.mine and user is not None:
        qs = qs.filter(handler__user=user)
    if params.q:
        q = params.q
        condition = Q(name_of_insured__icontains=q)
        if params.category in ('', Category.MOTOR):
            condition |= Q(motor_details__registration_number__icontains=q.replace(' ', '').upper())
        if q.isdigit():
            condition |= Q(pk=int(q))
        qs = qs.filter(condition)
    return qs


def count_for(params, qs, user=None):
    """Exact count, cached briefly per filter combination (and invalidated on save)."""
    filters = params.filter_dict()
    if params.mine and user is not None:
        filters['mine_user'] = user.pk
    unfiltered = filters == {'status': 'all'}
    if unfiltered:
        estimate = estimated_total_claims()
        if estimate and estimate >= ESTIMATE_THRESHOLD:
            return estimate, True
    key = 'claims:count:%s:%s' % (_count_generation(),
                                  hashlib.sha1(json.dumps(filters, sort_keys=True, default=str).encode()).hexdigest())
    total = cache.get(key)
    if total is None:
        total = qs.count()
        cache.set(key, total, FILTERED_COUNT_TTL)
    return total, False


# ----------------------------------------------------------------------------
# Ordering and keyset pagination
# ----------------------------------------------------------------------------
def _db_sort(sort):
    """Map a public sort key to (db field, descending). days_pending is the
    reverse of intimation_date, which is indexed."""
    desc = sort.startswith('-')
    bare = sort.lstrip('-')
    if bare == 'days_pending':
        return 'intimation_date', not desc
    return bare, desc


def _encode_cursor(value, pk):
    if isinstance(value, (datetime.date, datetime.datetime)):
        value = value.isoformat()
    elif value is not None and not isinstance(value, (str, int, float)):
        value = str(value)
    return base64.urlsafe_b64encode(json.dumps([value, pk], separators=(',', ':')).encode()).decode().rstrip('=')


def _decode_cursor(token, db_field):
    try:
        raw = base64.urlsafe_b64decode(token + '=' * (-len(token) % 4))
        value, pk = json.loads(raw)
        pk = int(pk)
    except Exception:
        raise ListParamsError('Invalid page cursor')
    if db_field in ('intimation_date', 'date_of_loss') and value is not None:
        value = _parse_date(value)
        if value is None:
            raise ListParamsError('Invalid page cursor')
    return value, pk


def _seek(db_field, desc, value, pk, forward):
    after = forward != desc  # moving towards larger values?
    op = 'gt' if after else 'lt'
    if db_field == 'id':
        return Q(**{f'id__{op}': pk})
    return Q(**{f'{db_field}__{op}': value}) | Q(**{db_field: value, f'id__{op}': pk})


@dataclass
class Page:
    rows: list
    total: int
    total_is_estimate: bool
    start: int
    end: int
    next_cursor: str | None
    prev_cursor: str | None
    offset: int
    uses_keyset: bool


def paginate(params, qs, values_fields, user=None):
    total, estimated = count_for(params, qs, user)
    db_field, desc = _db_sort(params.sort)
    qs = qs.with_days_pending()
    keyset = params.sort.lstrip('-') in KEYSET_SORTS
    size = params.page_size

    def ordered(reverse=False):
        d = desc != reverse
        prefix = '-' if d else ''
        if db_field == 'id':
            return qs.order_by(f'{prefix}id')
        # Empty values always sort last, whichever the direction.
        expr = F(db_field).desc(nulls_last=True) if d else F(db_field).asc(nulls_last=True)
        return qs.order_by(expr, f'{prefix}id')

    fields = tuple(dict.fromkeys(values_fields + ('id', db_field)))
    if keyset and (params.after or params.before):
        cursor = params.after or params.before
        forward = bool(params.after)
        value, pk = _decode_cursor(cursor, db_field)
        page_qs = ordered(reverse=not forward).filter(_seek(db_field, desc, value, pk, forward))
        rows = list(page_qs.values(*fields)[:size + 1])
        has_more = len(rows) > size
        rows = rows[:size]
        if not forward:
            rows.reverse()
        offset = params.offset
        has_next = has_more if forward else True
        has_prev = True if forward else has_more
    else:
        offset = params.offset if not keyset else 0
        rows = list(ordered().values(*fields)[offset:offset + size + 1])
        has_next = len(rows) > size
        rows = rows[:size]
        has_prev = offset > 0

    if keyset:
        next_cursor = _encode_cursor(rows[-1][db_field], rows[-1]['id']) if rows and has_next else None
        prev_cursor = _encode_cursor(rows[0][db_field], rows[0]['id']) if rows and has_prev else None
    else:
        next_cursor = str(offset + size) if has_next else None
        prev_cursor = str(max(offset - size, 0)) if has_prev else None
    start = offset + 1 if rows else 0
    return Page(rows=rows, total=total, total_is_estimate=estimated, start=start, end=offset + len(rows),
                next_cursor=next_cursor, prev_cursor=prev_cursor, offset=offset, uses_keyset=keyset)


def values_for(columns):
    sources = [COLUMNS[c].source for c in columns if c in COLUMNS]
    return tuple(dict.fromkeys(['id', 'name_of_insured', 'status', 'category', 'days_pending'] + sources))
