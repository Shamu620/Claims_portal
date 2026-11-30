"""Reports read from ClaimMonthlySummary (a few hundred rows) instead of
scanning every claim. The summary is rebuilt nightly and, for the affected
months, after every claim save (see services._after_commit)."""
import calendar
import datetime
import logging
from dataclasses import dataclass

from django.core.cache import cache
from django.db import transaction
from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from .models import DAYS_DANGER, Branch, Category, Claim, ClaimMonthlySummary, Status, SubStatus, Underwriter

logger = logging.getLogger(__name__)


# ============================================================================
# Summary rebuild
# ============================================================================
def _month_q(field, months):
    q = Q()
    for m in months:
        q |= Q(**{f'{field}__gte': m, f'{field}__lt': _add_months(m, 1)})
    return q


def _add_months(day, n):
    month = day.month - 1 + n
    year = day.year + month // 12
    return datetime.date(year, month % 12 + 1, 1)


def rebuild_summary(months=None):
    """Recompute summary rows. `months` = iterable of first-of-month dates; None = everything."""
    months = sorted({m.replace(day=1) for m in months}) if months else None
    base = Claim.objects.all()
    dims = ('month', 'underwriter_id', 'category', 'branch_id')
    closed = Q(status=Status.CLOSED)
    buckets = {}

    def bucket(row):
        key = (row['month'], row['underwriter_id'], row['category'], row['branch_id'])
        if key not in buckets:
            buckets[key] = ClaimMonthlySummary(month=key[0], underwriter_id=key[1], category=key[2],
                                               branch_id=key[3])
        return buckets[key]

    lodged_qs = base if months is None else base.filter(_month_q('intimation_date', months))
    for row in (lodged_qs.annotate(month=TruncMonth('intimation_date')).values(*dims).annotate(
            n=Count('id'), pending=Count('id', filter=Q(status=Status.PENDING)), closed=Count('id', filter=closed),
            paid=Count('id', filter=closed & Q(sub_status=SubStatus.PAID)),
            rejected=Count('id', filter=closed & Q(sub_status=SubStatus.REJECTED)),
            tat_sum=Sum('tat_dv', filter=closed & Q(tat_dv__isnull=False)),
            tat_n=Count('tat_dv', filter=closed & Q(tat_dv__isnull=False)))):
        b = bucket(row)
        b.lodged, b.lodged_pending, b.lodged_closed = row['n'], row['pending'], row['closed']
        b.lodged_paid, b.lodged_rejected = row['paid'], row['rejected']
        b.lodged_tat_dv_sum, b.lodged_tat_dv_count = row['tat_sum'] or 0, row['tat_n']

    closed_qs = base.filter(closed, closure_date__isnull=False)
    if months is not None:
        closed_qs = closed_qs.filter(_month_q('closure_date', months))
    for row in closed_qs.annotate(month=TruncMonth('closure_date')).values(*dims).annotate(
            n=Count('id'), paid=Count('id', filter=Q(sub_status=SubStatus.PAID)),
            rejected=Count('id', filter=Q(sub_status=SubStatus.REJECTED))):
        b = bucket(row)
        b.closed, b.closed_paid, b.closed_rejected = row['n'], row['paid'], row['rejected']

    dv_qs = base.filter(date_dv_issued__isnull=False)
    if months is not None:
        dv_qs = dv_qs.filter(_month_q('date_dv_issued', months))
    for row in dv_qs.annotate(month=TruncMonth('date_dv_issued')).values(*dims).annotate(
            n=Count('id'), tat_sum=Sum('tat_dv'), tat_n=Count('tat_dv')):
        b = bucket(row)
        b.dv_issued, b.dv_tat_sum, b.dv_tat_count = row['n'], row['tat_sum'] or 0, row['tat_n']

    with transaction.atomic():
        existing = ClaimMonthlySummary.objects.all()
        if months is not None:
            existing = existing.filter(month__in=months)
        existing.delete()
        ClaimMonthlySummary.objects.bulk_create(buckets.values(), batch_size=1000)
    cache.delete_many(['reports:ready'])
    _bump_report_cache()
    logger.info('Report summary rebuilt (%s months, %s rows)', 'all' if months is None else len(months),
                len(buckets))
    return len(buckets)


def ensure_summary():
    """Build the summary once if it has never been built (e.g. right after migrating)."""
    if cache.get('reports:ready'):
        return
    if not ClaimMonthlySummary.objects.exists() and Claim.objects.exists():
        if cache.add('reports:building', 1, 300):
            try:
                rebuild_summary()
            finally:
                cache.delete('reports:building')
    cache.set('reports:ready', 1, 3600)


def _bump_report_cache():
    try:
        cache.incr('reports:generation')
    except ValueError:
        cache.set('reports:generation', 1, None)


def report_cache_key(name, filters):
    import hashlib
    digest = hashlib.sha1(filters.cache_key().encode()).hexdigest()  # safe for every cache backend
    return f'reports:{cache.get("reports:generation") or 0}:{name}:{digest}'


# ============================================================================
# Filters
# ============================================================================
PRESETS = (('month', 'This month'), ('quarter', 'This quarter'), ('year', 'This year'), ('custom', 'Custom'))


@dataclass
class ReportFilters:
    preset: str
    start: datetime.date
    end: datetime.date
    category: str = ''
    branch: str = ''
    underwriter: str = ''

    @classmethod
    def from_request(cls, get):
        today = timezone.localdate()
        preset = get.get('range') or 'year'
        start = end = None
        if preset == 'month':
            start, end = today.replace(day=1), today
        elif preset == 'quarter':
            q_start_month = 3 * ((today.month - 1) // 3) + 1
            start, end = datetime.date(today.year, q_start_month, 1), today
        elif preset == 'custom':
            try:
                start = datetime.date.fromisoformat(get.get('from') or '')
                end = datetime.date.fromisoformat(get.get('to') or '')
            except ValueError:
                start = end = None
            if start and end and start > end:
                start, end = end, start
            if start and end and (end - start).days > 366 * 5:
                start = end.replace(year=end.year - 5)
        if start is None or end is None:
            preset = 'year' if preset != 'custom' else 'custom'
            start, end = datetime.date(today.year, 1, 1), today
            if preset == 'custom':
                preset = 'year'
        category = get.get('category') or ''
        return cls(preset=preset, start=start, end=end,
                   category=category if category in Category.values else '',
                   branch=(get.get('branch') or '')[:100], underwriter=(get.get('underwriter') or '')[:100])

    def months(self):
        out, m = [], self.start.replace(day=1)
        while m <= self.end:
            out.append(m)
            m = _add_months(m, 1)
        return out

    def summary_qs(self):
        qs = ClaimMonthlySummary.objects.filter(month__gte=self.start.replace(day=1), month__lte=self.end)
        if self.category:
            qs = qs.filter(category=self.category)
        if self.branch:
            qs = qs.filter(branch__name=self.branch)
        if self.underwriter:
            qs = qs.filter(underwriter__name=self.underwriter)
        return qs

    def cache_key(self):
        return f'{self.start}:{self.end}:{self.category}:{self.branch}:{self.underwriter}'

    def query(self):
        q = {'range': self.preset}
        if self.preset == 'custom':
            q.update({'from': self.start.isoformat(), 'to': self.end.isoformat()})
        for key in ('category', 'branch', 'underwriter'):
            if getattr(self, key):
                q[key] = getattr(self, key)
        return q

    @property
    def label(self):
        return f'{self.start:%d %b %Y} – {self.end:%d %b %Y}'


def month_label(m, multi_year):
    return m.strftime('%b %Y') if multi_year else m.strftime('%b')


def _pct(num, den, digits=1):
    return round(num * 100.0 / den, digits) if den else None


# ============================================================================
# Report data
# ============================================================================
def underwriter_report(f):
    key = report_cache_key('uw', f)
    cached = cache.get(key)
    if cached is not None:
        return cached
    ensure_summary()
    qs = f.summary_qs()
    rows = (qs.values('underwriter__name').annotate(
        total=Sum('lodged'), closed=Sum('lodged_closed'), pending=Sum('lodged_pending'), paid=Sum('lodged_paid'),
        rejected=Sum('lodged_rejected'), tat_sum=Sum('lodged_tat_dv_sum'), tat_n=Sum('lodged_tat_dv_count'))
        .order_by('underwriter__name'))
    months = f.months()
    spark = {}
    for row in qs.values('underwriter__name', 'month').annotate(c=Sum('closed'), p=Sum('closed_paid')):
        spark.setdefault(row['underwriter__name'], {})[row['month']] = _pct(row['p'], row['c'])

    data, totals = [], dict(total=0, closed=0, pending=0, paid=0, rejected=0, tat_sum=0, tat_n=0)
    for row in rows:
        if not row['total'] and not spark.get(row['underwriter__name']):
            continue
        for k in totals:
            totals[k] += row[k] or 0
        data.append({
            'underwriter': row['underwriter__name'],
            'total': row['total'] or 0, 'closed': row['closed'] or 0, 'pending': row['pending'] or 0,
            'settlement_ratio': _pct(row['paid'] or 0, row['closed'] or 0),
            'rejection_rate': _pct(row['rejected'] or 0, row['total'] or 0),
            'avg_tat_dv': round(row['tat_sum'] / row['tat_n'], 1) if row['tat_n'] else None,
            'spark': [spark.get(row['underwriter__name'], {}).get(m) for m in months],
        })
    data.sort(key=lambda r: (r['settlement_ratio'] is None, -(r['settlement_ratio'] or 0), r['underwriter']))
    result = {
        'rows': data,
        'totals': {
            'total': totals['total'], 'closed': totals['closed'], 'pending': totals['pending'],
            'settlement_ratio': _pct(totals['paid'], totals['closed']),
            'avg_tat_dv': round(totals['tat_sum'] / totals['tat_n'], 1) if totals['tat_n'] else None,
        },
        'months': [m.isoformat() for m in months],
    }
    cache.set(key, result, 300)
    return result


def trends_report(f):
    key = report_cache_key('trends', f)
    cached = cache.get(key)
    if cached is not None:
        return cached
    ensure_summary()
    months = f.months()
    multi_year = months[0].year != months[-1].year
    labels = [month_label(m, multi_year) for m in months]
    index = {m: i for i, m in enumerate(months)}
    qs = f.summary_qs()
    n = len(months)
    lodged, closed, tat, settle = [0] * n, [0] * n, [None] * n, [None] * n
    for row in qs.values('month').annotate(lodged=Sum('lodged'), closed=Sum('closed'), paid=Sum('closed_paid'),
                                           tat_sum=Sum('dv_tat_sum'), tat_n=Sum('dv_tat_count')):
        i = index.get(row['month'])
        if i is None:
            continue
        lodged[i], closed[i] = row['lodged'] or 0, row['closed'] or 0
        tat[i] = round(row['tat_sum'] / row['tat_n'], 1) if row['tat_n'] else None
        settle[i] = _pct(row['paid'] or 0, row['closed'] or 0)
    per_uw = {}
    for row in qs.values('underwriter__name', 'month').annotate(c=Sum('closed'), p=Sum('closed_paid')):
        i = index.get(row['month'])
        if i is not None and row['c']:
            per_uw.setdefault(row['underwriter__name'], [None] * n)[i] = _pct(row['p'], row['c'])
    result = {
        'labels': labels,
        'lodged': lodged, 'closed': closed, 'avg_tat_dv': tat, 'settlement_ratio': settle,
        'per_underwriter': [{'name': k, 'data': v} for k, v in sorted(per_uw.items())],
    }
    cache.set(key, result, 300)
    return result


# ============================================================================
# Dashboard
# ============================================================================
def _trend(now, before, higher_is_better=True):
    if now is None or before is None:
        return None
    diff = round(now - before, 1)
    if diff == 0:
        return {'dir': 'flat', 'diff': 0, 'good': None}
    return {'dir': 'up' if diff > 0 else 'down', 'diff': abs(diff),
            'good': (diff > 0) == higher_is_better}


def _pending_as_of(day, extra=Q()):
    """Claims that were pending on `day` (lodged by then and not closed by then)."""
    return Claim.objects.filter(extra, intimation_date__lte=day).filter(
        Q(status=Status.PENDING) | Q(closure_date__gt=day)).count()


def dashboard_kpis(user=None):
    key = f'reports:{cache.get("reports:generation") or 0}:{cache.get("claims:count-generation") or 0}:dash'
    cached = cache.get(key)
    if cached is not None:
        return cached
    today = timezone.localdate()
    month_start = today.replace(day=1)
    prev_month_end = month_start - datetime.timedelta(days=1)
    prev_month_start = prev_month_end.replace(day=1)
    month_ago = today - datetime.timedelta(days=30)
    over_cut = today - datetime.timedelta(days=DAYS_DANGER)

    pending = Claim.objects.filter(status=Status.PENDING).count()
    pending_before = _pending_as_of(month_ago)
    # Same number of days into the previous month, for a fair comparison.
    same_day_prev = min(today.day, calendar.monthrange(prev_month_start.year, prev_month_start.month)[1])
    closed_month = Claim.objects.filter(status=Status.CLOSED, closure_date__gte=month_start,
                                        closure_date__lte=today).count()
    closed_prev = Claim.objects.filter(status=Status.CLOSED, closure_date__gte=prev_month_start,
                                       closure_date__lte=prev_month_start.replace(day=same_day_prev)).count()

    def settlement(start, end):
        agg = Claim.objects.filter(status=Status.CLOSED, closure_date__gt=start, closure_date__lte=end).aggregate(
            closed=Count('id'), paid=Count('id', filter=Q(sub_status=SubStatus.PAID)))
        return _pct(agg['paid'], agg['closed'])

    def avg_tat(start, end):
        v = Claim.objects.filter(date_dv_issued__gt=start, date_dv_issued__lte=end).aggregate(
            v=Avg('tat_dv'))['v']
        return round(v, 1) if v is not None else None

    d90 = today - datetime.timedelta(days=90)
    d180 = today - datetime.timedelta(days=180)
    ratio, ratio_prev = settlement(d90, today), settlement(d180, d90)
    tat, tat_prev = avg_tat(d90, today), avg_tat(d180, d90)
    over15 = Claim.objects.filter(status=Status.PENDING, intimation_date__lt=over_cut).count()
    over15_prev = _pending_as_of(month_ago, Q(intimation_date__lt=month_ago - datetime.timedelta(days=DAYS_DANGER)))

    kpis = [
        {'key': 'pending', 'label': 'Pending claims', 'value': pending, 'icon': 'inbox',
         'trend': _trend(pending, pending_before, higher_is_better=False), 'vs': 'vs 30 days ago',
         'url': '/Home/claims/all/'},
        {'key': 'closed', 'label': 'Closed this month', 'value': closed_month, 'icon': 'check-circle',
         'trend': _trend(closed_month, closed_prev), 'vs': 'vs same point last month',
         'url': '/Home/claims/all/?status=Closed&sort=-closure_date'},
        {'key': 'ratio', 'label': 'Settlement ratio (90 days)', 'value': ratio, 'suffix': '%', 'icon': 'percent',
         'trend': _trend(ratio, ratio_prev), 'vs': 'vs previous 90 days',
         'url': '/Home/reports/underwriters/?range=quarter'},
        {'key': 'tat', 'label': 'Avg. DV turnaround', 'value': tat, 'suffix': ' days', 'icon': 'clock',
         'trend': _trend(tat, tat_prev, higher_is_better=False), 'vs': 'vs previous 90 days',
         'url': '/Home/reports/trends/'},
        {'key': 'over15', 'label': 'Pending over 15 days', 'value': over15, 'icon': 'alert-triangle',
         'trend': _trend(over15, over15_prev, higher_is_better=False), 'vs': 'vs 30 days ago',
         'url': '/Home/claims/all/?age=over', 'danger': True},
    ]
    cache.set(key, kpis, 60)
    return kpis


def my_work(user):
    """Pending count by age bucket for the signed-in handler (or everyone)."""
    today = timezone.localdate()
    qs = Claim.objects.filter(status=Status.PENDING)
    linked = user is not None and hasattr(user, 'handler_profile')
    try:
        linked = linked and user.handler_profile is not None
    except Exception:
        linked = False
    if linked:
        qs = qs.filter(handler__user=user)
    warn_cut = today - datetime.timedelta(days=10)
    over_cut = today - datetime.timedelta(days=DAYS_DANGER)
    agg = qs.aggregate(ok=Count('id', filter=Q(intimation_date__gte=warn_cut)),
                       warn=Count('id', filter=Q(intimation_date__lt=warn_cut, intimation_date__gte=over_cut)),
                       over=Count('id', filter=Q(intimation_date__lt=over_cut)))
    return {'mine': linked, 'buckets': [
        {'label': '0–10 days', 'value': agg['ok'], 'tone': 'success', 'age': 'ok'},
        {'label': '11–15 days', 'value': agg['warn'], 'tone': 'warning', 'age': 'warn'},
        {'label': 'Over 15 days', 'value': agg['over'], 'tone': 'danger', 'age': 'over'},
    ]}


def lodged_vs_closed_12m():
    ensure_summary()
    today = timezone.localdate()
    start = _add_months(today.replace(day=1), -11)
    f = ReportFilters(preset='custom', start=start, end=today)
    t = trends_report(f)
    return {'labels': t['labels'], 'lodged': t['lodged'], 'closed': t['closed']}


def needs_attention(limit=10):
    today = timezone.localdate()
    over_cut = today - datetime.timedelta(days=DAYS_DANGER)
    base = Claim.objects.filter(status=Status.PENDING).with_days_pending().select_related('handler', 'underwriter')
    oldest = list(base.order_by('intimation_date', 'id')[:limit])
    with_uw = list(base.filter(sub_status=SubStatus.WITH_UNDERWRITER, intimation_date__lt=over_cut)
                   .order_by('intimation_date', 'id')[:limit])
    return {'oldest': oldest, 'with_underwriter': with_uw}


def filter_options():
    """Lists for report filters (from the reference tables, never hard-coded)."""
    return {
        'branches': list(Branch.objects.values_list('name', flat=True)),
        'underwriters': list(Underwriter.objects.values_list('name', flat=True)),
        'categories': Category.choices,
    }
