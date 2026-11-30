import datetime
import io
import json
import logging
from decimal import Decimal

import xlsxwriter
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.db.models import Avg, Count, FloatField, Q
from django.db.models.functions import Cast, TruncMonth
from django.http import FileResponse, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_GET, require_POST
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response

from .models import CATEGORY_DISPLAY, DETAIL_RELATION, Claim
from .serializers import SERIALIZER_BY_CATEGORY

logger = logging.getLogger(__name__)

MONTH_LABELS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

# DataTables paging limits
DEFAULT_PAGE_LENGTH = 100
MAX_PAGE_LENGTH = 500
MAX_ALL_ROWS = 1000  # used when DataTables sends length=-1 ("All")


# ============================================================================
# Permissions
# ============================================================================
def user_role(user):
    """Return the user's portal role ('Admin' / 'Sub-Admin') or None."""
    try:
        return user.more_user_details.role
    except (ObjectDoesNotExist, AttributeError):
        return None


class HasClaimsRole(BasePermission):
    """Claims may only be changed by portal users (Admin or Sub-Admin) or superusers."""
    message = 'Your account does not have a claims role.'

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and (user.is_superuser or user_role(user) in ('Admin', 'Sub-Admin')))


class IsPortalAdmin(BasePermission):
    message = 'Only administrators can do this.'

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and (user.is_superuser or user_role(user) == 'Admin'))


# ============================================================================
# Small helpers
# ============================================================================
def _fmt_date(value, fmt='%Y-%m-%d'):
    return value.strftime(fmt) if value else ""


def _fmt_local_date(value, fmt='%Y-%m-%d'):
    """Format an aware datetime in local (Nairobi) time."""
    if not value:
        return ""
    if timezone.is_aware(value):
        value = timezone.localtime(value)
    return value.strftime(fmt)


def _money(value):
    return "" if value is None else str(value)


def _detail_or_none(claim, related_name):
    """Return the claim's detail row, or None if it is missing (never raises)."""
    try:
        return getattr(claim, related_name)
    except ObjectDoesNotExist:
        return None


def _json_error(message, status_code):
    return JsonResponse({"error": message}, status=status_code)


def _request_data(request):
    """Accept JSON bodies or form-encoded posts."""
    if request.content_type == 'application/json':
        try:
            data = json.loads(request.body or '{}')
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}
        return data if isinstance(data, dict) else {}
    return request.POST


def pending_category_counts():
    """Pending-claim counts for the category cards (one query)."""
    counts = Claim.objects.filter(status='Pending').aggregate(
        total=Count('id'),
        motor=Count('id', filter=Q(category='Motor')),
        non_motor=Count('id', filter=Q(category='Non_Motor')),
        credit_life=Count('id', filter=Q(category='Credit_Life')),
        legal=Count('id', filter=Q(category='Legal')),
    )
    return {
        "total_pending_claims": counts['total'],
        "total_pending_motor_claims": counts['motor'],
        "total_pending_non_motor_claims": counts['non_motor'],
        "total_pending_credit_life_claims": counts['credit_life'],
        "total_pending_legal_claims": counts['legal'],
    }


# ============================================================================
# Pages
# ============================================================================
def _claims_page(template_name):
    @login_required(login_url='login_page')
    @require_GET
    def view(request):
        return render(request, template_name, pending_category_counts())
    view.__name__ = template_name.replace('.html', '_page')
    return view


all_pending_claims_page = _claims_page('all_pending_claims.html')
motor_claims_pending_page = _claims_page('motor_claims.html')
non_motor_claims_pending_page = _claims_page('non_motor_claims.html')
credit_life_claims_pending_page = _claims_page('credit_life_claims.html')
legal_claims_page = _claims_page('legal_claims.html')


@login_required(login_url='login_page')
@require_GET
def reports_underwriter_performance_page(request):
    # One query for the per-underwriter table.
    underwriter_metrics = Claim.objects.values('underwriter').annotate(
        total_claims=Count('id'),
        closed_claims=Count('id', filter=Q(status='Closed')),
        pending_claims=Count('id', filter=Q(status='Pending')),
        paid_claims=Count('id', filter=Q(status='Closed', sub_status='Paid')),
        rejected_claims=Count('id', filter=Q(sub_status='Rejected')),
        avg_tat=Avg('tat_dv', filter=Q(status='Closed')),
    ).order_by('underwriter')

    underwriter_data = []
    total_claims_all = total_closed_claims = total_pending_claims = total_paid_claims = 0

    for row in underwriter_metrics:
        total = row['total_claims'] or 0
        closed = row['closed_claims'] or 0
        pending = row['pending_claims'] or 0
        paid = row['paid_claims'] or 0
        avg_tat = row['avg_tat']

        total_claims_all += total
        total_closed_claims += closed
        total_pending_claims += pending
        total_paid_claims += paid

        underwriter_data.append({
            'underwriter_name': row['underwriter'],
            'total_claims_per_underwriter': total,
            'closed_claims': closed,
            'pending_claims': pending,
            # Settlement ratio = paid / closed (the same definition as the overall figure below)
            'settlement_ratio': round(paid / closed * 100, 2) if closed else 0.0,
            'average_tat_dv': round(avg_tat, 1) if avg_tat is not None else 0.0,
            'rejection_rate': round(row['rejected_claims'] / total * 100, 2) if total else 0.0,
        })

    # Sort by settlement ratio, best first
    sorted_underwriter_data = sorted(underwriter_data, key=lambda x: x['settlement_ratio'], reverse=True)

    # Overall average TAT is weighted by claim (not an average of averages) and
    # ignores claims without a TAT instead of counting them as 0.
    overall_avg_tat = Claim.objects.filter(status='Closed', tat_dv__isnull=False).aggregate(v=Avg('tat_dv'))['v']

    context = {
        "underwriter_data": sorted_underwriter_data,
        "underwriter_metrics": {
            'total_claims_all': total_claims_all,
            'total_closed_claims_all': total_closed_claims,
            'total_pending_claims_all': total_pending_claims,
            'overall_settlement_ratio': round(total_paid_claims / total_closed_claims * 100, 2) if total_closed_claims else 0,
            'average_turnaround_time_all': round(overall_avg_tat, 2) if overall_avg_tat is not None else 0,
        },
    }
    return render(request, 'reports_underwriter_performance.html', context)


@login_required(login_url='login_page')
@require_GET
def reports_claims_data_page(request):
    return render(request, 'reports_claims_data_page.html')


@login_required(login_url='login_page')
@require_GET
def reports_trends_page(request):
    today = timezone.localdate()
    try:
        year = int(request.GET.get('year', today.year))
    except (TypeError, ValueError):
        year = today.year
    if not 2000 <= year <= today.year + 1:
        year = today.year

    def month_index(value):
        return value.month - 1  # TruncMonth on a DateField returns a date

    # Lodged vs closed: always 12 entries in calendar order.
    lodged_closed = [{'month': label, 'lodged': 0, 'closed': 0} for label in MONTH_LABELS]
    lodged_by_month = (Claim.objects.filter(intimation_date__year=year)
                       .annotate(month=TruncMonth('intimation_date'))
                       .values('month').annotate(n=Count('id')))
    for row in lodged_by_month:
        lodged_closed[month_index(row['month'])]['lodged'] = row['n']
    closed_by_month = (Claim.objects.filter(closure_date__year=year)
                       .annotate(month=TruncMonth('closure_date'))
                       .values('month').annotate(n=Count('id')))
    for row in closed_by_month:
        lodged_closed[month_index(row['month'])]['closed'] = row['n']

    # Settlement ratio per underwriter per month (single pass, O(N)).
    per_underwriter_rows = (Claim.objects.filter(closure_date__year=year, status='Closed')
                            .annotate(month=TruncMonth('closure_date'))
                            .values('month', 'underwriter')
                            .annotate(paid_claims=Count('id', filter=Q(sub_status='Paid')), closed_claims=Count('id'))
                            .annotate(settlement_ratio=Cast('paid_claims', FloatField()) * 100.0 / Cast('closed_claims', FloatField()))
                            .order_by('underwriter', 'month'))
    by_underwriter = {}
    for row in per_underwriter_rows:
        ratio = row['settlement_ratio']
        by_underwriter.setdefault(row['underwriter'], {})[MONTH_LABELS[month_index(row['month'])]] = (
            round(ratio, 2) if ratio is not None else None
        )
    each_underwriter_data = [{"underwriter": name, "data": data} for name, data in sorted(by_underwriter.items())]

    # Average DV turnaround per month (null when a month has no TAT values).
    avg_tat = [{'month': label, 'avg_tat': None} for label in MONTH_LABELS]
    avg_tat_rows = (Claim.objects.filter(date_dv_issued__year=year)
                    .annotate(month=TruncMonth('date_dv_issued'))
                    .values('month').annotate(avg_tat=Avg('tat_dv')))
    for row in avg_tat_rows:
        if row['avg_tat'] is not None:
            avg_tat[month_index(row['month'])]['avg_tat'] = round(row['avg_tat'], 2)

    # Overall settlement ratio per month.
    avg_settlement = [{'month': label, 'settlement_ratio': None} for label in MONTH_LABELS]
    settlement_rows = (Claim.objects.filter(closure_date__year=year, status='Closed')
                       .annotate(month=TruncMonth('closure_date'))
                       .values('month')
                       .annotate(total_closed=Count('id'), paid_claims=Count('id', filter=Q(sub_status='Paid'))))
    for row in settlement_rows:
        if row['total_closed']:
            avg_settlement[month_index(row['month'])]['settlement_ratio'] = round(
                row['paid_claims'] * 100.0 / row['total_closed'], 2)

    context = {
        "report_year": year,
        "lodged_closed_trends": lodged_closed,
        "settlement_ratio_per_underwriter_per_month": each_underwriter_data,
        "avg_tat_data_per_month": avg_tat,
        "avg_settlement_ratio_per_month": avg_settlement,
    }
    return render(request, 'reports_trends_page.html', context)


# ============================================================================
# Excel exports
# ============================================================================
# Column definitions: (header, getter(claim, details) -> value)
_D = 'date'  # marker: value is a date


def _col(header, getter, kind=None):
    return (header, getter, kind)


COMMON_LEADING = [
    _col('Circumstance', lambda c, d: c.circumstance),
    _col('Sum Insured', lambda c, d: c.sum_insured),
    _col('Status', lambda c, d: c.status),
    _col('Sub Status', lambda c, d: c.sub_status or ""),
    _col('Intimation Date', lambda c, d: c.intimation_date, _D),
    _col('Date of Loss', lambda c, d: c.date_of_loss, _D),
    _col('Documented?', lambda c, d: "Yes" if c.documented else "No"),
    _col('Date Fully Documented', lambda c, d: c.date_fully_documented, _D),
    _col('Underwriter', lambda c, d: c.underwriter),
    _col('Handler', lambda c, d: c.handler),
    _col('Branch', lambda c, d: c.branch),
    _col('Notes', lambda c, d: c.notes or ""),
]

DV_COLUMNS = [
    _col('Date DV Issued', lambda c, d: c.date_dv_issued, _D),
    _col('DV Amount', lambda c, d: c.dv_amount),
    _col('Date DV Returned', lambda c, d: c.date_dv_returned, _D),
    _col('Closure Date', lambda c, d: c.closure_date, _D),
    _col('Tat DV', lambda c, d: c.tat_dv),
    _col('Tat Cl', lambda c, d: c.tat_cl),
    _col('Amount Paid', lambda c, d: c.amount_paid),
]


def _attr(name, related):
    return lambda c, d: (getattr(d.get(related), name, None) if d.get(related) else None) or ""


REG = _col('Registration Number', _attr('registration_number', 'motor_details'))
MOTOR_CLASS = _col('Motor Class', _attr('motor_class', 'motor_details'))
ASSESSOR = _col('Assessor', _attr('assessor', 'motor_details'))
COVER = _col('Cover Type', _attr('cover_type', 'non_motor_details'))
TRIGGER = _col('Claim Trigger', _attr('claim_trigger', 'credit_life_details'))

# category -> (columns right after "Category", columns at the end)
CATEGORY_EXPORT_COLUMNS = {
    'Motor': ([REG, MOTOR_CLASS], [ASSESSOR]),
    'Non_Motor': ([COVER], []),
    'Credit_Life': ([TRIGGER], []),
    '': ([], [REG, MOTOR_CLASS, ASSESSOR, COVER, TRIGGER]),
    'Legal': ([], [REG, MOTOR_CLASS, ASSESSOR, COVER, TRIGGER]),
}


def _export_columns(category, include_dv):
    first, last = CATEGORY_EXPORT_COLUMNS[category]
    columns = [
        _col('Claim Id', lambda c, d: c.id),
        _col('Client', lambda c, d: c.name_of_insured),
        _col('Category', lambda c, d: CATEGORY_DISPLAY.get(c.category, c.category)),
    ]
    columns += first + COMMON_LEADING
    if include_dv:
        columns += DV_COLUMNS
    return columns + last


def _export_queryset(status_value, data):
    """Build the filtered export queryset, or return None for an invalid category."""
    category = data.get('categoryFilter') or ""
    if category not in CATEGORY_EXPORT_COLUMNS:
        return None, category

    qs = Claim.objects.all()
    if status_value:
        qs = qs.filter(status=status_value)
    if category:
        qs = qs.filter(category=category)
    if category in DETAIL_RELATION:
        qs = qs.select_related(DETAIL_RELATION[category][0])
    else:
        qs = qs.select_related('motor_details', 'non_motor_details', 'credit_life_details')

    filters = {
        'status': data.get('statusFilter'),
        'sub_status': data.get('subStatusFilter'),
        'handler': data.get('handlerFilter'),
        'underwriter': data.get('underwriterFilter'),
        'branch': data.get('branchFilter'),
    }
    if status_value:
        filters.pop('status')
    for field, value in filters.items():
        if value:
            qs = qs.filter(**{field: value})
    return qs.order_by('id'), category


def _xlsx_response(queryset, columns, file_prefix):
    """Stream the queryset straight into an .xlsx workbook.

    * strings_to_formulas/urls are OFF, so a value like "=HYPERLINK(...)" is
      written as plain text (no formula injection).
    * numbers and dates are written as real numbers/dates so Excel can sum/sort.
    * constant_memory flushes each row to a temp file instead of keeping the whole
      sheet in memory; there is no intermediate CSV copy.
    """
    output = io.BytesIO()
    workbook = xlsxwriter.Workbook(output, {
        'constant_memory': True,
        'strings_to_formulas': False,
        'strings_to_urls': False,
        'strings_to_numbers': False,
    })
    worksheet = workbook.add_worksheet("Claims")
    header_fmt = workbook.add_format({'bold': True, 'bg_color': '#0F1F38', 'font_color': 'white'})
    id_fmt = workbook.add_format({'bold': True, 'bg_color': '#FFFF00', 'font_color': 'black'})
    date_fmt = workbook.add_format({'num_format': 'dd-mm-yyyy'})
    money_fmt = workbook.add_format({'num_format': '#,##0.00'})

    for col_idx, (header, _, _) in enumerate(columns):
        worksheet.write_string(0, col_idx, header, header_fmt)

    detail_names = ('motor_details', 'non_motor_details', 'credit_life_details')
    for row_idx, claim in enumerate(queryset.iterator(chunk_size=2000), start=1):
        details = {name: _detail_or_none(claim, name) for name in detail_names}
        for col_idx, (_, getter, kind) in enumerate(columns):
            value = getter(claim, details)
            if col_idx == 0:
                worksheet.write_number(row_idx, col_idx, value, id_fmt)
            elif value is None or value == "":
                worksheet.write_blank(row_idx, col_idx, None)
            elif kind == _D:
                worksheet.write_datetime(row_idx, col_idx,
                                         datetime.datetime.combine(value, datetime.time()), date_fmt)
            elif isinstance(value, Decimal):
                worksheet.write_number(row_idx, col_idx, float(value), money_fmt)
            elif isinstance(value, (int, float)) and not isinstance(value, bool):
                worksheet.write_number(row_idx, col_idx, value)
            else:
                worksheet.write_string(row_idx, col_idx, str(value))

    workbook.close()
    output.seek(0)
    stamp = timezone.localtime().strftime('%d%m%Y_%H%M%S')
    return FileResponse(
        output,
        as_attachment=True,
        filename=f"{file_prefix}_{stamp}.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _download(request, status_value, include_dv, file_prefix):
    data = _request_data(request)
    queryset, category = _export_queryset(status_value, data)
    if queryset is None:
        return _json_error('Invalid category filter', 400)
    try:
        return _xlsx_response(queryset, _export_columns(category, include_dv), file_prefix)
    except Exception:
        logger.exception("Export %s failed", file_prefix)
        return _json_error('The report could not be generated. Please try again.', 500)


@login_required(login_url='login_page')
@require_POST
def download_pending_claims(request):
    return _download(request, 'Pending', include_dv=False, file_prefix='Pending_Claims_Report')


@login_required(login_url='login_page')
@require_POST
def download_closed_claims(request):
    return _download(request, 'Closed', include_dv=True, file_prefix='Closed_Claims_Report')


@login_required(login_url='login_page')
@require_POST
def download_total_claims(request):
    return _download(request, None, include_dv=True, file_prefix='Claims_Report')


# ============================================================================
# Report detail endpoints (one claim)
# ============================================================================
def _report_claim_details(claim_id, claim_category, status_value):
    if claim_category not in DETAIL_RELATION:
        return _json_error("Invalid Category!", 400)
    related_name = DETAIL_RELATION[claim_category][0]

    qs = Claim.objects.with_days_pending().select_related(related_name).filter(id=claim_id, category=claim_category)
    if status_value:
        qs = qs.filter(status=status_value)
    claim = qs.first()
    if claim is None:
        return _json_error("This claim was not found. It may have been closed, moved or deleted. "
                           "Please refresh the table.", 404)

    detail = _detail_or_none(claim, related_name)
    data = {
        "documented": "Yes" if claim.documented else "No",
        "date_fully_documented": _fmt_date(claim.date_fully_documented),
        "sub_status": claim.sub_status,
        "notes": claim.notes or "",
        "closure_date": _fmt_date(claim.closure_date),
        "tat_cl": "" if claim.tat_cl is None else claim.tat_cl,
        "tat_dv": "" if claim.tat_dv is None else claim.tat_dv,
        "circumstance": claim.circumstance,
        "date_dv_issued": _fmt_date(claim.date_dv_issued),
        "dv_amount": claim.dv_amount if claim.dv_amount is not None else "",
        "date_dv_returned": _fmt_date(claim.date_dv_returned),
        "amount_paid": claim.amount_paid if claim.amount_paid is not None else "",
        "created_at": _fmt_local_date(claim.created_at),
        "updated_at": _fmt_local_date(claim.updated_at),
        # 0 is a valid value (lodged today); only None means closed.
        "days_pending": "__Closed__" if claim.days_pending is None else claim.days_pending,
        "status": claim.status,
    }
    if claim_category == 'Motor':
        data.update({
            "registration_number": getattr(detail, 'registration_number', "") or "",
            "motor_class": getattr(detail, 'motor_class', "") or "",
            "assessor": getattr(detail, 'assessor', "") or "",
        })
    elif claim_category == 'Non_Motor':
        data["cover_type"] = getattr(detail, 'cover_type', "") or ""
    else:
        data["claim_trigger"] = getattr(detail, 'claim_trigger', "") or ""
    return JsonResponse(data)


@login_required(login_url='login_page')
@require_GET
def pending_claims_details_one(request, claim_id, claim_category):
    return _report_claim_details(claim_id, claim_category, 'Pending')


@login_required(login_url='login_page')
@require_GET
def closed_claims_details_one(request, claim_id, claim_category):
    return _report_claim_details(claim_id, claim_category, 'Closed')


@login_required(login_url='login_page')
@require_GET
def total_claims_details_one(request, claim_id, claim_category):
    return _report_claim_details(claim_id, claim_category, None)


# ============================================================================
# DataTables server-side list endpoints
# ============================================================================
class DataTablesParamsError(ValueError):
    pass


def _datatables_params(request, columns_order_map, default_order="intimation_date"):
    try:
        draw = int(request.POST.get('draw', 1))
        start = int(request.POST.get('start', 0))
        length = int(request.POST.get('length', DEFAULT_PAGE_LENGTH))
    except (TypeError, ValueError):
        raise DataTablesParamsError("Invalid pagination parameters")
    start = max(start, 0)
    if length == -1:  # DataTables "All"
        length = MAX_ALL_ROWS
    length = min(max(length, 1), MAX_PAGE_LENGTH if length != MAX_ALL_ROWS else MAX_ALL_ROWS)

    try:
        order_column_index = int(request.POST.get('order[0][column]', 0))
    except (TypeError, ValueError):
        order_column_index = 0
    order_field = columns_order_map.get(order_column_index, default_order)
    descending = request.POST.get('order[0][dir]', 'asc') == 'desc'
    prefix = '-' if descending else ''
    ordering = [f'{prefix}{order_field}']
    if order_field != 'id':
        ordering.append(f'{prefix}id')  # unique tie-breaker => stable pagination

    search_value = request.POST.get('search[value]', '').strip()[:100]
    return draw, start, length, ordering, search_value


def _apply_filters(qs, request, mapping):
    """mapping: POST key -> model field."""
    applied = False
    for post_key, field in mapping.items():
        value = request.POST.get(post_key, '').strip()
        if value:
            qs = qs.filter(**{field: value})
            applied = True
    return qs, applied


def _datatables_response(request, base_qs, columns_order_map, filter_mapping, search_builder, values_fields,
                         row_builder, annotate_days_pending=False):
    try:
        draw, start, length, ordering, search_value = _datatables_params(request, columns_order_map)
    except DataTablesParamsError as exc:
        return _json_error(str(exc), 400)

    # Counts run on the plain queryset (no days_pending annotation needed).
    records_total = base_qs.count()
    filtered_qs, applied = _apply_filters(base_qs, request, filter_mapping)
    if search_value:
        filtered_qs = filtered_qs.filter(search_builder(search_value))
        applied = True
    records_filtered = filtered_qs.count() if applied else records_total

    page_qs = filtered_qs
    needs_days_pending = annotate_days_pending or any('days_pending' in o for o in ordering)
    if needs_days_pending:
        page_qs = page_qs.with_days_pending()
    page_qs = page_qs.values(*values_fields).order_by(*ordering)[start:start + length]

    return JsonResponse({
        "draw": draw,
        "recordsTotal": records_total,
        "recordsFiltered": records_filtered,
        "data": [row_builder(row) for row in page_qs],
    })


def _name_search(value):
    return Q(name_of_insured__icontains=value)


@login_required(login_url='login_page')
@require_POST
def total_claims(request):
    columns = {0: "name_of_insured", 1: "status", 2: "category", 3: "underwriter", 4: "intimation_date",
               5: "date_of_loss", 6: "handler", 7: "branch", 8: "sum_insured"}
    return _datatables_response(
        request, Claim.objects.all(), columns,
        {'handler': 'handler', 'category': 'category', 'underwriter': 'underwriter',
         'status': 'status', 'branch': 'branch'},
        _name_search,
        ('id', 'name_of_insured', 'status', 'category', 'underwriter', 'intimation_date', 'date_of_loss',
         'handler', 'branch', 'sum_insured'),
        lambda c: {
            "id": c['id'],
            "name_of_insured": c['name_of_insured'],
            "status": c['status'],
            "category": c['category'],
            "underwriter": c['underwriter'],
            "intimation_date": _fmt_date(c['intimation_date']),
            "date_of_loss": _fmt_date(c['date_of_loss']),
            "handler": c['handler'],
            "branch": c['branch'],
            "sum_insured": c['sum_insured'],
        },
    )


@login_required(login_url='login_page')
@require_POST
def closed_claims(request):
    columns = {0: "name_of_insured", 1: "category", 2: "underwriter", 3: "intimation_date", 4: "date_of_loss",
               5: "handler", 6: "branch", 7: "sum_insured", 8: "sub_status", 9: "amount_paid", 10: "id"}
    return _datatables_response(
        request, Claim.objects.filter(status='Closed'), columns,
        {'handler': 'handler', 'category': 'category', 'underwriter': 'underwriter',
         'subStatus': 'sub_status', 'branch': 'branch'},
        _name_search,
        ('name_of_insured', 'category', 'underwriter', 'intimation_date', 'date_of_loss', 'handler', 'branch',
         'sum_insured', 'sub_status', 'amount_paid', 'id'),
        lambda c: {
            "name_of_insured": c['name_of_insured'],
            "category": c['category'],
            "underwriter": c['underwriter'],
            "intimation_date": _fmt_date(c['intimation_date']),
            "date_of_loss": _fmt_date(c['date_of_loss']),
            "handler": c['handler'],
            "branch": c['branch'],
            "sum_insured": c['sum_insured'],
            "sub_status": c['sub_status'],
            "amount_paid": c['amount_paid'],
            "id": c['id'],
        },
    )


@login_required(login_url='login_page')
@require_POST
def pending_claims(request):
    columns = {0: "name_of_insured", 1: "category", 2: "underwriter", 3: "intimation_date", 4: "date_of_loss",
               5: "days_pending", 6: "documented", 7: "date_fully_documented", 8: "handler", 9: "branch",
               10: "sub_status", 11: "sum_insured", 12: "id"}
    return _datatables_response(
        request, Claim.objects.filter(status='Pending'), columns,
        {'handler': 'handler', 'category': 'category', 'underwriter': 'underwriter',
         'subStatus': 'sub_status', 'branch': 'branch'},
        _name_search,
        ('name_of_insured', 'category', 'underwriter', 'intimation_date', 'date_of_loss', 'days_pending',
         'documented', 'date_fully_documented', 'handler', 'branch', 'sub_status', 'sum_insured', 'id'),
        lambda c: {
            "name_of_insured": c['name_of_insured'],
            "category": c['category'],
            "underwriter": c['underwriter'],
            "intimation_date": _fmt_date(c['intimation_date']),
            "date_of_loss": _fmt_date(c['date_of_loss']),
            "days_pending": c["days_pending"],
            "documented": c["documented"],
            "date_fully_documented": _fmt_date(c["date_fully_documented"]),
            "handler": c['handler'],
            "branch": c['branch'],
            "sub_status": c["sub_status"],
            "sum_insured": c['sum_insured'],
            "id": c['id'],
        },
        annotate_days_pending=True,
    )


@login_required(login_url='login_page')
@require_POST
def all_pending_claims(request):
    columns = {0: "name_of_insured", 1: "category", 2: "underwriter", 3: "intimation_date", 4: "date_of_loss",
               5: "days_pending", 6: "documented", 7: "date_fully_documented", 8: "handler", 9: "sub_status",
               10: "branch"}
    return _datatables_response(
        request, Claim.objects.filter(status='Pending'), columns,
        {'handler': 'handler', 'sub_status': 'sub_status', 'branch': 'branch'},
        _name_search,
        ('id', 'name_of_insured', 'category', 'underwriter', 'intimation_date', 'date_of_loss', 'documented',
         'date_fully_documented', 'handler', 'sub_status', 'branch', 'days_pending', 'sum_insured'),
        lambda c: {
            "id": c['id'],
            "name_of_insured": c['name_of_insured'],
            "category": c['category'],
            "underwriter": c['underwriter'],
            "intimation_date": _fmt_date(c['intimation_date']),
            "date_of_loss": _fmt_date(c['date_of_loss']),
            "days_pending": c['days_pending'],
            "documented": "Yes" if c['documented'] else "No",
            "date_fully_documented": _fmt_date(c['date_fully_documented']),
            "handler": c['handler'],
            "sub_status": c['sub_status'],
            "branch": c['branch'],
            "sum_insured": c['sum_insured'],
        },
        annotate_days_pending=True,
    )


def _category_row(extra):
    """Row builder for the three category tables; `extra` maps output key -> values() key."""
    def build(c):
        row = {
            "id": c['id'],
            "name_of_insured": c['name_of_insured'],
            "circumstance": c['circumstance'],
            "intimation_date": _fmt_date(c['intimation_date']),
            "date_of_loss": _fmt_date(c['date_of_loss']),
            "handler": c['handler'],
            "days_pending": c['days_pending'],  # 0 stays 0
            "underwriter": c['underwriter'],
            "documented": c['documented'],
            "date_fully_documented": _fmt_date(c['date_fully_documented']),
            "sub_status": c['sub_status'],
            "branch": c['branch'],
            "sum_insured": c['sum_insured'],
        }
        for out_key, values_key in extra.items():
            row[out_key] = c.get(values_key) or ""
        return row
    return build


CATEGORY_LIST_VALUES = ('id', 'name_of_insured', 'circumstance', 'intimation_date', 'date_of_loss', 'handler',
                        'days_pending', 'underwriter', 'documented', 'date_fully_documented', 'sub_status',
                        'branch', 'sum_insured')
CATEGORY_LIST_FILTERS = {'handler': 'handler', 'sub_status': 'sub_status', 'branch': 'branch'}


@login_required(login_url='login_page')
@require_POST
def pending_motor_claims(request):
    columns = {0: "id", 1: "name_of_insured", 2: "motor_details__registration_number",
               3: "motor_details__motor_class", 4: "circumstance", 5: "intimation_date", 6: "date_of_loss",
               7: "handler", 8: "days_pending", 9: "underwriter", 10: "documented", 11: "date_fully_documented",
               12: "sub_status", 13: "branch"}
    return _datatables_response(
        request, Claim.objects.filter(status='Pending', category='Motor'), columns, CATEGORY_LIST_FILTERS,
        lambda v: Q(motor_details__registration_number__icontains=v) | Q(name_of_insured__icontains=v),
        CATEGORY_LIST_VALUES + ('motor_details__registration_number', 'motor_details__motor_class'),
        _category_row({"registration_number": 'motor_details__registration_number',
                       "motor_class": 'motor_details__motor_class'}),
        annotate_days_pending=True,
    )


@login_required(login_url='login_page')
@require_POST
def pending_non_motor_claims(request):
    columns = {0: "id", 1: "name_of_insured", 2: "non_motor_details__cover_type", 3: "circumstance",
               4: "intimation_date", 5: "date_of_loss", 6: "handler", 7: "days_pending", 8: "underwriter",
               9: "documented", 10: "date_fully_documented", 11: "sub_status", 12: "branch", 13: "sum_insured"}
    return _datatables_response(
        request, Claim.objects.filter(status='Pending', category='Non_Motor'), columns, CATEGORY_LIST_FILTERS,
        _name_search,
        CATEGORY_LIST_VALUES + ('non_motor_details__cover_type',),
        _category_row({"cover_type": 'non_motor_details__cover_type'}),
        annotate_days_pending=True,
    )


@login_required(login_url='login_page')
@require_POST
def pending_credit_life_claims(request):
    columns = {0: "id", 1: "name_of_insured", 2: "credit_life_details__claim_trigger", 3: "circumstance",
               4: "intimation_date", 5: "date_of_loss", 6: "handler", 7: "days_pending", 8: "underwriter",
               9: "documented", 10: "date_fully_documented", 11: "sub_status", 12: "branch", 13: "sum_insured"}
    return _datatables_response(
        request, Claim.objects.filter(status='Pending', category='Credit_Life'), columns, CATEGORY_LIST_FILTERS,
        _name_search,
        CATEGORY_LIST_VALUES + ('credit_life_details__claim_trigger',),
        _category_row({"claim_trigger": 'credit_life_details__claim_trigger'}),
        annotate_days_pending=True,
    )


# ============================================================================
# Category-page detail endpoints (one claim, full data for the edit dialog)
# ============================================================================
def _claim_full_details(claim_id, category):
    related_name = DETAIL_RELATION[category][0]
    claim = (Claim.objects.with_days_pending().select_related(related_name)
             .filter(pk=claim_id, category=category).first())
    if claim is None:
        return _json_error("Claim was not found. It may have been moved or deleted.", 404)

    detail = _detail_or_none(claim, related_name)
    data = {
        "id": claim.id,
        "category": claim.category,
        "name_of_insured": claim.name_of_insured,
        "intimation_date": _fmt_date(claim.intimation_date),
        "date_of_loss": _fmt_date(claim.date_of_loss),
        "documented": claim.documented,
        "date_fully_documented": _fmt_date(claim.date_fully_documented),
        "underwriter": claim.underwriter,
        "branch": claim.branch,
        "handler": claim.handler,
        "status": claim.status,
        "sub_status": claim.sub_status or "",
        "circumstance": claim.circumstance,
        "notes": claim.notes or "",
        "sum_insured": _money(claim.sum_insured),
        "dv_amount": _money(claim.dv_amount),
        "date_dv_issued": _fmt_date(claim.date_dv_issued),
        "date_dv_returned": _fmt_date(claim.date_dv_returned),
        "closure_date": _fmt_date(claim.closure_date),
        "amount_paid": _money(claim.amount_paid),
        "tat_cl": claim.tat_cl,
        "tat_dv": claim.tat_dv,
        "days_pending": claim.days_pending,
        # Local-time ISO string. Also used as the optimistic-concurrency token.
        "last_updated_at": timezone.localtime(claim.updated_at).isoformat() if claim.updated_at else None,
    }
    if category == 'Motor':
        data.update({
            "registration_number": getattr(detail, 'registration_number', "") or "",
            "motor_class": getattr(detail, 'motor_class', "") or "",
            "assessor": getattr(detail, 'assessor', "") or "",
        })
    elif category == 'Non_Motor':
        data["cover_type"] = getattr(detail, 'cover_type', "") or ""
    else:
        data["claim_trigger"] = getattr(detail, 'claim_trigger', "") or ""
    return JsonResponse(data)


@login_required(login_url='login_page')
@require_GET
def motor_claim_details_one(request, claim_id):
    return _claim_full_details(claim_id, 'Motor')


@login_required(login_url='login_page')
@require_GET
def non_motor_claim_details_one(request, claim_id):
    return _claim_full_details(claim_id, 'Non_Motor')


@login_required(login_url='login_page')
@require_GET
def credit_life_claim_details_one(request, claim_id):
    return _claim_full_details(claim_id, 'Credit_Life')


# ============================================================================
# Create / update
# ============================================================================
@api_view(['POST'])
@permission_classes([IsAuthenticated, HasClaimsRole])
def add_new_claim(request):
    if not isinstance(request.data, dict):
        return Response({"error": "Expected a JSON object."}, status=status.HTTP_400_BAD_REQUEST)
    category = request.data.get('category')
    serializer_class = SERIALIZER_BY_CATEGORY.get(category)
    if serializer_class is None:
        return Response({"error": f"Category '{category}' is not supported"}, status=status.HTTP_400_BAD_REQUEST)

    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    serializer.save()
    return Response(serializer.data, status=status.HTTP_201_CREATED)


# Kept for backwards compatibility: the old /create_claim/ URL now uses the same view.
create_claim = add_new_claim


def _parse_client_timestamp(value):
    if not value or not isinstance(value, str):
        return None
    parsed = parse_datetime(value.strip())
    if parsed is None:
        return None
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed)
    return parsed


@api_view(['PATCH'])
@permission_classes([IsAuthenticated, HasClaimsRole])
def update_claim(request, pk):
    if not isinstance(request.data, dict):
        return Response({"error": "Expected a JSON object."}, status=status.HTTP_400_BAD_REQUEST)

    with transaction.atomic():
        # Lock the row so two simultaneous saves are serialised.
        claim = Claim.objects.select_for_update().filter(pk=pk).first()
        if claim is None:
            return Response({"error": f"Claim no. {pk} was not found"}, status=status.HTTP_404_NOT_FOUND)

        # The serializer is chosen from the STORED category, never from the client.
        serializer_class = SERIALIZER_BY_CATEGORY.get(claim.category)
        if serializer_class is None:
            return Response({"error": "This claim has an unsupported category."}, status=status.HTTP_400_BAD_REQUEST)

        expected = request.data.get('expected_updated_at')
        if expected:
            expected_dt = _parse_client_timestamp(expected)
            if expected_dt is None:
                return Response({"error": "Invalid expected_updated_at value."}, status=status.HTTP_400_BAD_REQUEST)
            if abs((claim.updated_at - expected_dt).total_seconds()) > 0.001:
                return Response(
                    {"error": "This claim was changed by another user after you opened it. "
                              "Please reopen the claim to see the latest data and try again."},
                    status=status.HTTP_409_CONFLICT,
                )

        payload = {k: v for k, v in request.data.items() if k != 'expected_updated_at'}
        serializer = serializer_class(instance=claim, data=payload, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
    return Response(serializer.data, status=status.HTTP_200_OK)


# ============================================================================
# Development helper: bulk insert (DEBUG + Admin only, all-or-nothing)
# ============================================================================
MAX_BULK_CLAIMS = 1000


@api_view(['POST'])
@permission_classes([IsAuthenticated, IsPortalAdmin])
def add_new_claims_bulk(request):
    if not settings.DEBUG:
        return Response({"error": "Not available outside DEBUG mode"}, status=status.HTTP_403_FORBIDDEN)

    claims_data = request.data
    if not isinstance(claims_data, list) or not claims_data:
        return Response({"error": "Request body must be a non-empty list of claim objects"},
                        status=status.HTTP_400_BAD_REQUEST)
    if len(claims_data) > MAX_BULK_CLAIMS:
        return Response({"error": f"At most {MAX_BULK_CLAIMS} claims per request"},
                        status=status.HTTP_400_BAD_REQUEST)

    serializers_to_save = []
    errors = []
    for index, claim in enumerate(claims_data):
        if not isinstance(claim, dict):
            errors.append({"index": index, "error": "each item must be an object"})
            continue
        serializer_class = SERIALIZER_BY_CATEGORY.get(claim.get('category'))
        if serializer_class is None:
            errors.append({"index": index, "claim_id": claim.get("claim_id"),
                           "error": f"invalid category '{claim.get('category')}'"})
            continue
        # "claim_id" (e.g. "CLM-1001") is a seed-data label, not a model field
        serializer = serializer_class(data={k: v for k, v in claim.items() if k != "claim_id"})
        if serializer.is_valid():
            serializers_to_save.append(serializer)
        else:
            errors.append({"index": index, "claim_id": claim.get("claim_id"), "errors": serializer.errors})

    if errors:
        # Nothing is saved unless every item is valid.
        return Response({"created_count": 0, "errors": errors}, status=status.HTTP_400_BAD_REQUEST)

    with transaction.atomic():
        for serializer in serializers_to_save:
            serializer.save()
    return Response({"created_count": len(serializers_to_save), "errors": []}, status=status.HTTP_201_CREATED)


# ============================================================================
# JSON APIs (paginated)
# ============================================================================
MAX_API_PAGE_SIZE = 100


def _paginate(request, queryset):
    try:
        page = max(int(request.query_params.get('page', 1)), 1)
        page_size = min(max(int(request.query_params.get('page_size', 50)), 1), MAX_API_PAGE_SIZE)
    except (TypeError, ValueError):
        page, page_size = 1, 50
    total = queryset.count()
    offset = (page - 1) * page_size
    return total, page, page_size, queryset[offset:offset + page_size]


def _serialize_mixed(claims):
    """Serialize each claim with the serializer for ITS OWN category."""
    data = []
    for claim in claims:
        serializer_class = SERIALIZER_BY_CATEGORY.get(claim.category)
        if serializer_class is None:
            continue
        data.append(serializer_class(claim).data)
    return data


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def view_claim_api(request):
    queryset = Claim.objects.filter(category='Motor').select_related('motor_details').order_by('id')
    total, page, page_size, page_qs = _paginate(request, queryset)
    return Response({"count": total, "page": page, "page_size": page_size, "results": _serialize_mixed(page_qs)})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def search_claim(request, search_value):
    search_value = (search_value or '').strip()[:100]
    if not search_value:
        return Response({"error": "A search value is required"}, status=status.HTTP_400_BAD_REQUEST)
    queryset = (Claim.objects.filter(name_of_insured__icontains=search_value)
                .select_related('motor_details', 'non_motor_details', 'credit_life_details')
                .order_by('id'))
    total, page, page_size, page_qs = _paginate(request, queryset)
    if total == 0:
        return Response({"error": "No claim matches that name"}, status=status.HTTP_404_NOT_FOUND)
    return Response({"count": total, "page": page, "page_size": page_size, "results": _serialize_mixed(page_qs)})
