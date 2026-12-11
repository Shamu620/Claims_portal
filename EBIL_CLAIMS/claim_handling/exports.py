"""Excel exports. Small exports stream straight back; large ones become a
background job (tasks.run_export) and the user gets a toast + download link."""
import datetime
import io
import logging
import operator
from decimal import Decimal

import xlsxwriter
from django.core.files.base import ContentFile
from django.utils import timezone

from .models import CATEGORY_DISPLAY, Category

logger = logging.getLogger(__name__)

_D = 'date'


def _col(header, getter, kind=None):
    return (header, getter, kind)


def _name(obj):
    return obj.name if obj is not None else ''


def _detail_attr(related, attr):
    def get(claim):
        try:
            detail = getattr(claim, related)
        except Exception:
            return ''
        value = getattr(detail, attr, None)
        return _name(value) if hasattr(value, 'name') else (value or '')
    return get


BASE_COLUMNS = [
    _col('Claim Id', lambda c: c.id),
    _col('Client', lambda c: c.name_of_insured),
    _col('Category', lambda c: CATEGORY_DISPLAY.get(c.category, c.category)),
]
COMMON = [
    _col('Circumstance', lambda c: _name(c.circumstance)),
    _col('Sum Insured', lambda c: c.sum_insured),
    _col('Status', lambda c: c.status),
    _col('Sub Status', lambda c: c.sub_status or ''),
    _col('Intimation Date', lambda c: c.intimation_date, _D),
    _col('Date of Loss', lambda c: c.date_of_loss, _D),
    _col('Days Pending', lambda c: c.days_pending if getattr(c, 'days_pending', None) is not None else ''),
    _col('Documented?', lambda c: 'Yes' if c.documented else 'No'),
    _col('Date Fully Documented', lambda c: c.date_fully_documented, _D),
    _col('Underwriter', lambda c: _name(c.underwriter)),
    _col('Handler', lambda c: _name(c.handler)),
    _col('Branch', lambda c: _name(c.branch)),
    _col('Notes', lambda c: c.notes or ''),
]
DV = [
    _col('Date DV Issued', lambda c: c.date_dv_issued, _D),
    _col('DV Amount', lambda c: c.dv_amount),
    _col('Date DV Returned', lambda c: c.date_dv_returned, _D),
    _col('Closure Date', lambda c: c.closure_date, _D),
    _col('Tat DV', lambda c: c.tat_dv),
    _col('Tat Cl', lambda c: c.tat_cl),
    _col('Amount Paid', lambda c: c.amount_paid),
]
REG = _col('Registration Number', _detail_attr('motor_details', 'registration_number'))
MOTOR_CLASS = _col('Motor Class', _detail_attr('motor_details', 'motor_class'))
ASSESSOR = _col('Assessor', _detail_attr('motor_details', 'assessor'))
COVER = _col('Cover Type', _detail_attr('non_motor_details', 'cover_type'))
TRIGGER = _col('Claim Trigger', _detail_attr('credit_life_details', 'claim_trigger'))

CATEGORY_COLUMNS = {
    Category.MOTOR: ([REG, MOTOR_CLASS], [ASSESSOR]),
    Category.NON_MOTOR: ([COVER], []),
    Category.CREDIT_LIFE: ([TRIGGER], []),
    '': ([], [REG, MOTOR_CLASS, ASSESSOR, COVER, TRIGGER]),
}

SELECT_RELATED = {
    Category.MOTOR: ('motor_details__motor_class', 'motor_details__assessor'),
    Category.NON_MOTOR: ('non_motor_details__cover_type',),
    Category.CREDIT_LIFE: ('credit_life_details__claim_trigger',),
    '': ('motor_details__motor_class', 'motor_details__assessor', 'non_motor_details__cover_type',
         'credit_life_details__claim_trigger'),
}


def export_columns(category, include_dv=True):
    first, last = CATEGORY_COLUMNS.get(category or '', CATEGORY_COLUMNS[''])
    return BASE_COLUMNS + first + COMMON + (DV if include_dv else []) + last


def export_queryset(qs, category):
    return (qs.with_days_pending().with_refs()
            .select_related(*SELECT_RELATED.get(category or '', SELECT_RELATED['']))
            .order_by('id'))


def write_workbook(rows, columns, sheet_name='Claims'):
    """Write rows into an .xlsx and return the bytes.

    strings_to_formulas/urls are OFF, so "=HYPERLINK(...)" is written as text
    (no formula injection). Numbers and dates are real numbers and dates.
    """
    output = io.BytesIO()
    workbook = xlsxwriter.Workbook(output, {'constant_memory': True, 'strings_to_formulas': False,
                                            'strings_to_urls': False, 'strings_to_numbers': False})
    sheet = workbook.add_worksheet(sheet_name[:31])
    header_fmt = workbook.add_format({'bold': True, 'bg_color': '#0F1F38', 'font_color': 'white'})
    id_fmt = workbook.add_format({'bold': True})
    date_fmt = workbook.add_format({'num_format': 'dd-mm-yyyy'})
    money_fmt = workbook.add_format({'num_format': '#,##0.00'})
    for col, (header, _, _) in enumerate(columns):
        sheet.write_string(0, col, header, header_fmt)
        sheet.set_column(col, col, max(12, min(len(header) + 4, 40)))
    sheet.freeze_panes(1, 0)
    count = 0
    for r, obj in enumerate(rows, start=1):
        count += 1
        for c, (_, getter, kind) in enumerate(columns):
            value = getter(obj)
            if c == 0 and isinstance(value, int):
                sheet.write_number(r, c, value, id_fmt)
            elif value is None or value == '':
                sheet.write_blank(r, c, None)
            elif kind == _D and isinstance(value, datetime.date):
                sheet.write_datetime(r, c, datetime.datetime.combine(value, datetime.time()), date_fmt)
            elif isinstance(value, Decimal):
                sheet.write_number(r, c, float(value), money_fmt)
            elif isinstance(value, (int, float)) and not isinstance(value, bool):
                sheet.write_number(r, c, value)
            else:
                sheet.write_string(r, c, str(value))
    workbook.close()
    return output.getvalue(), count


def file_name(prefix):
    return f"{prefix}_{timezone.localtime().strftime('%d%m%Y_%H%M%S')}.xlsx"


def claims_workbook(qs, category, include_dv=True):
    return write_workbook(export_queryset(qs, category).iterator(chunk_size=2000),
                          export_columns(category, include_dv))


def table_workbook(headers, rows, sheet_name='Data'):
    """Generic table export (report chart data)."""
    columns = [(h, operator.itemgetter(i), None) for i, h in enumerate(headers)]
    data, _ = write_workbook(rows, columns, sheet_name)
    return data


def save_job_file(job, content, name):
    job.file.save(name, ContentFile(content), save=False)
    job.file_name = name
