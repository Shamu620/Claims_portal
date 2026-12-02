"""Dashboard (landing page) and Reports & Analysis (one page, three tabs)."""
import io

from django.http import FileResponse, Http404
from django.shortcuts import render
from django.views.decorators.http import require_GET

from core.permissions import Action, can, require_action

from .. import exports, queries, reports
from .claims import _list_context
from .common import portal_login_required, wants_partial

# ============================================================================
# Small server-side SVG chart helpers (no Chart.js on the dashboard)
# ============================================================================
LINE_W, LINE_H, PAD_L, PAD_R, PAD_T, PAD_B = 640, 220, 40, 12, 12, 28


def _nice_max(value):
    if value <= 0:
        return 1
    for step in (5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 2000, 2500, 5000, 10000):
        if value <= step * 4:
            return -(-value // step) * step
    return value


def _line_chart(labels, series):
    """series: [(key, label, values)] -> geometry for an inline SVG line chart."""
    n = len(labels)
    top = _nice_max(max([v or 0 for _, _, vals in series for v in vals] + [0]))
    plot_w = LINE_W - PAD_L - PAD_R
    plot_h = LINE_H - PAD_T - PAD_B

    def x(i):
        return round(PAD_L + (plot_w * i / (n - 1) if n > 1 else plot_w / 2), 1)

    def y(v):
        return round(PAD_T + plot_h - (plot_h * (v or 0) / top), 1)

    out = []
    for key, label, vals in series:
        pts = [(x(i), y(v), v, labels[i]) for i, v in enumerate(vals)]
        out.append({'key': key, 'label': label,
                    'points': ' '.join(f'{px},{py}' for px, py, _, _ in pts),
                    'area': (f'{PAD_L},{PAD_T + plot_h} ' + ' '.join(f'{px},{py}' for px, py, _, _ in pts)
                             + f' {x(n - 1)},{PAD_T + plot_h}') if pts else '',
                    'dots': [{'x': px, 'y': py, 'value': v, 'label': lab} for px, py, v, lab in pts]})
    grid = [{'y': y(top * i / 4), 'value': int(top * i / 4)} for i in range(5)]
    return {'w': LINE_W, 'h': LINE_H, 'series': out, 'grid': grid, 'plot_left': PAD_L, 'plot_right': LINE_W - PAD_R,
            'xlabels': [{'x': x(i), 'label': lab} for i, lab in enumerate(labels)], 'label_y': LINE_H - 8}


def _sparkline(values, w=96, h=24):
    pts = [(i, v) for i, v in enumerate(values) if v is not None]
    if not pts:
        return ''
    n = max(len(values) - 1, 1)
    return ' '.join(f'{round(2 + (w - 4) * i / n, 1)},{round(h - 2 - (h - 4) * v / 100, 1)}' for i, v in pts)


def _tone(ratio, good=80, ok=50, higher_is_better=True):
    if ratio is None:
        return 'neutral'
    if not higher_is_better:
        return 'success' if ratio <= ok else 'warning' if ratio <= good else 'danger'
    return 'success' if ratio >= good else 'warning' if ratio >= ok else 'danger'


# ============================================================================
# Dashboard
# ============================================================================
@portal_login_required
@require_action(Action.VIEW)
@require_GET
def dashboard(request):
    kpis = reports.dashboard_kpis(request.user)
    work = reports.my_work(request.user)
    trend = reports.lodged_vs_closed_12m()
    attention = reports.needs_attention()
    total_work = sum(b['value'] for b in work['buckets']) or 1
    for b in work['buckets']:
        b['pct'] = round(b['value'] * 100 / total_work, 1)
    chart = _line_chart(trend['labels'], [('lodged', 'Lodged', trend['lodged']),
                                          ('closed', 'Closed', trend['closed'])])
    summary = (f"Over the last 12 months {sum(trend['lodged']):,} claims were lodged and "
               f"{sum(trend['closed']):,} were closed. "
               + '; '.join(f"{lab}: {lo} lodged, {cl} closed"
                           for lab, lo, cl in zip(trend['labels'], trend['lodged'], trend['closed'])) + '.')
    work_summary = ', '.join(f"{b['label']}: {b['value']}" for b in work['buckets'])
    return render(request, 'dashboard.html', {
        'kpis': kpis, 'work': work, 'work_summary': work_summary, 'chart': chart, 'chart_summary': summary,
        'attention': attention, 'can_create': can(request.user, Action.CREATE),
    })


# ============================================================================
# Reports
# ============================================================================
TABS = (('reports_underwriters', 'Underwriter performance'), ('reports_claims', 'Claims data'),
        ('reports_trends', 'Trends'))


def _filters(request):
    f = reports.ReportFilters.from_request(request.GET)
    if request.GET.get('range') == 'custom' and f.preset != 'custom':
        f.preset = 'custom'  # show the date inputs; the dates default to this year until chosen
    return f


def _report_context(request, f, tab):
    return {'filters': f, 'tab': tab, 'tabs': TABS, 'presets': reports.PRESETS,
            'options': reports.filter_options(), 'can_export': can(request.user, Action.EXPORT)}


@portal_login_required
@require_action(Action.VIEW)
@require_GET
def reports_underwriters(request):
    f = _filters(request)
    data = reports.underwriter_report(f)
    rows = []
    for r in data['rows']:
        rows.append({**r, 'spark_points': _sparkline(r['spark']),
                     'ratio_tone': _tone(r['settlement_ratio']),
                     'reject_tone': _tone(r['rejection_rate'], good=20, ok=10, higher_is_better=False)})
    context = _report_context(request, f, 'reports_underwriters')
    context.update({'rows': rows, 'totals': data['totals'],
                    'total_tone': _tone(data['totals']['settlement_ratio'])})
    return render(request, 'reports/underwriters.html', context)


@portal_login_required
@require_action(Action.VIEW)
@require_GET
def reports_trends(request):
    f = _filters(request)
    t = reports.trends_report(f)
    per_uw = sorted(t['per_underwriter'], key=lambda s: -sum(1 for v in s['data'] if v is not None))[:8]

    def describe(label, values, unit=''):
        parts = [f'{lab}: {v}{unit}' for lab, v in zip(t['labels'], values) if v is not None]
        return f"{label}. " + ('; '.join(parts) if parts else 'No data in this period') + '.'

    charts = {
        'labels': t['labels'], 'lodged': t['lodged'], 'closed': t['closed'],
        'settlement_ratio': t['settlement_ratio'], 'avg_tat_dv': t['avg_tat_dv'], 'per_underwriter': per_uw,
    }
    context = _report_context(request, f, 'reports_trends')
    context.update({
        'charts': charts,
        'summaries': {
            'lodged_closed': describe('Claims lodged per month', t['lodged']) + ' '
                             + describe('Claims closed per month', t['closed']),
            'settlement': describe('Settlement ratio per month', t['settlement_ratio'], '%'),
            'tat': describe('Average DV turnaround per month', t['avg_tat_dv'], ' days'),
            'per_uw': '; '.join(f"{s['name']}: " + ', '.join(f'{lab} {v}%' for lab, v in zip(t['labels'], s['data'])
                                                           if v is not None) for s in per_uw) or 'No data.',
        },
    })
    return render(request, 'reports/trends.html', context)


def _claims_get(request, f):
    """Map the report filters (date range etc.) onto the claims-list filters."""
    get = request.GET.copy()
    get.setdefault('status', 'all')
    get['date_from'] = f.start.isoformat()
    get['date_to'] = f.end.isoformat()
    return get


@portal_login_required
@require_action(Action.VIEW)
@require_GET
def reports_claims(request):
    f = _filters(request)
    original = request.GET
    request.GET = _claims_get(request, f)
    try:
        context = _list_context(request, queries.LISTS['all'], default_status='all')
    except queries.ListParamsError:
        request.GET = original.copy()
        for key in ('after', 'before', 'offset'):
            request.GET.pop(key, None)
        context = _list_context(request, queries.LISTS['all'], default_status='all')
    # Date chips come from the range selector; don't show them twice.
    context['chips'] = [c for c in context['chips'] if c['key'] not in ('date_from', 'date_to', 'category',
                                                                       'branch', 'underwriter')]
    context['export_query'] = request.GET.urlencode()
    if wants_partial(request, 'table-region'):
        return render(request, 'claims/_table.html', context)
    list_options = context['options']
    context.update(_report_context(request, f, 'reports_claims'))
    context['options'] = {**list_options, **context['options']}
    return render(request, 'reports/claims.html', context)


@portal_login_required
@require_action(Action.EXPORT)
@require_GET
def reports_data(request, report):
    f = _filters(request)
    if report == 'underwriters':
        data = reports.underwriter_report(f)
        headers = ['Underwriter', 'Claims lodged', 'Closed', 'Pending', 'Settlement ratio (%)',
                   'Rejection rate (%)', 'Avg. DV turnaround (days)']
        rows = [[r['underwriter'], r['total'], r['closed'], r['pending'], r['settlement_ratio'], r['rejection_rate'],
                 r['avg_tat_dv']] for r in data['rows']]
        name = 'Underwriter_Performance'
    elif report in ('lodged-closed', 'settlement', 'tat', 'per-underwriter'):
        t = reports.trends_report(f)
        if report == 'lodged-closed':
            headers = ['Month', 'Lodged', 'Closed']
            rows = [list(r) for r in zip(t['labels'], t['lodged'], t['closed'])]
        elif report == 'settlement':
            headers = ['Month', 'Settlement ratio (%)']
            rows = [list(r) for r in zip(t['labels'], t['settlement_ratio'])]
        elif report == 'tat':
            headers, rows = ['Month', 'Avg. DV turnaround (days)'], [list(r) for r in zip(t['labels'], t['avg_tat_dv'])]
        else:
            headers = ['Underwriter'] + t['labels']
            rows = [[s['name']] + s['data'] for s in t['per_underwriter']]
        name = f'Trends_{report}'
    else:
        raise Http404('Unknown report')
    content = exports.table_workbook(headers, rows, sheet_name=name[:31])
    return FileResponse(io.BytesIO(content), as_attachment=True, filename=exports.file_name(name),
                        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
