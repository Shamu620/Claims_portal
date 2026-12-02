"""Administration tools: Settings -> Lists (reference data) and the Excel import.

Reference values are never hard-deleted (claims PROTECT them): they are
deactivated, which hides them from new and edited claims but keeps old claims
intact. The Excel import validates every row with the same serializers as the
forms, shows a preview, and saves all rows in one transaction or none.
"""
import datetime
import io
import json
import logging
from decimal import Decimal

from django.contrib import messages
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core import audit
from core.permissions import Action, require_action

from .. import form_spec, queries, services
from ..models import (
    REFERENCE_MODELS,
    Category,
    Circumstance,
    ClaimHistory,
    Credit_LifeDetail,
    ImportBatch,
    MotorDetail,
    Non_MotorDetail,
)
from .common import is_htmx, portal_login_required, toast, trigger

logger = logging.getLogger(__name__)

# ============================================================================
# Settings -> Lists
# ============================================================================
LIST_INFO = {
    'branches': ('Branches', 'building', 'Where claims are lodged. Also each user\'s default branch.'),
    'handlers': ('Handlers', 'user', 'Claim handlers. Link a handler to a portal user in Users.'),
    'underwriters': ('Underwriters', 'shield', 'Insurers the claims are placed with.'),
    'circumstances': ('Circumstances', 'alert-triangle', 'Cause of loss / event. Each belongs to one category.'),
    'motor-classes': ('Motor classes', 'car', 'Vehicle classes for motor claims.'),
    'cover-types': ('Cover types', 'layers', 'Policy covers for non-motor claims.'),
    'claim-triggers': ('Claim triggers', 'percent', 'Triggering events for credit life claims.'),
    'assessors': ('Assessors', 'search', 'Motor assessors (optional on motor claims).'),
}
MAX_NAME = 100


def _model(kind):
    model = REFERENCE_MODELS.get(kind)
    if model is None:
        raise Http404('Unknown list')
    return model


def _usage(kind):
    """{pk: number of claims using the value} (soft-deleted claims included: they still reference it)."""
    if kind in ('branches', 'handlers', 'underwriters', 'circumstances'):
        field = {'branches': 'branch', 'handlers': 'handler', 'underwriters': 'underwriter',
                 'circumstances': 'circumstance'}[kind]
        from ..models import Claim
        rows = Claim.all_objects.values(field).annotate(n=Count('pk'))
        return {r[field]: r['n'] for r in rows}
    detail, field = {
        'motor-classes': (MotorDetail, 'motor_class'), 'assessors': (MotorDetail, 'assessor'),
        'cover-types': (Non_MotorDetail, 'cover_type'), 'claim-triggers': (Credit_LifeDetail, 'claim_trigger'),
    }[kind]
    return {r[field]: r['n'] for r in detail.objects.values(field).annotate(n=Count('pk'))}


def _clean_name(raw):
    return ' '.join((raw or '').split())


def _duplicate(model, name, category=None, exclude_pk=None):
    qs = model.objects.filter(name__iexact=name)
    if category is not None:
        qs = qs.filter(category=category)
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    return qs.exists()


@portal_login_required
@require_action(Action.MANAGE_LISTS)
@require_GET
def reference_lists(request):
    cards = []
    for kind, model in REFERENCE_MODELS.items():
        title, icon, description = LIST_INFO[kind]
        total = model.objects.count()
        active = model.objects.filter(is_active=True).count()
        cards.append({'kind': kind, 'title': title, 'icon': icon, 'description': description, 'total': total,
                      'active': active})
    return render(request, 'admin_tools/lists.html', {'cards': cards})


def _list_context(request, kind, errors=None, form_values=None):
    model = _model(kind)
    title, icon, description = LIST_INFO[kind]
    q = _clean_name(request.GET.get('q'))[:100]
    show = request.GET.get('show', 'all')
    items = model.objects.all()
    category = request.GET.get('category', '')
    if kind == 'circumstances' and category in Category.values:
        items = items.filter(category=category)
    if q:
        items = items.filter(name__icontains=q)
    if show == 'active':
        items = items.filter(is_active=True)
    elif show == 'inactive':
        items = items.filter(is_active=False)
    usage = _usage(kind)
    rows = [{'obj': obj, 'uses': usage.get(obj.pk, 0)} for obj in items.order_by(*model._meta.ordering)]
    return {
        'kind': kind, 'title': title, 'icon': icon, 'description': description, 'rows': rows,
        'has_category': kind == 'circumstances', 'categories': Category.choices,
        'filters': {'q': q, 'show': show, 'category': category},
        'errors': errors or {}, 'form_values': form_values or {},
        'item_errors': {},
    }


def _render_list(request, context, status=200):
    if is_htmx(request) and request.headers.get('HX-Target') == 'list-region' \
            and request.headers.get('HX-Boosted') != 'true':
        return render(request, 'admin_tools/_list_table.html', context, status=status)
    return render(request, 'admin_tools/list.html', context, status=status)


@portal_login_required
@require_action(Action.MANAGE_LISTS)
@require_http_methods(['GET', 'POST'])
def reference_list(request, kind):
    model = _model(kind)
    if request.method == 'GET':
        return _render_list(request, _list_context(request, kind))

    # Add a value
    name = _clean_name(request.POST.get('name'))
    category = request.POST.get('category') if kind == 'circumstances' else None
    errors = {}
    if not name:
        errors['name'] = 'Enter a name.'
    elif len(name) > MAX_NAME:
        errors['name'] = f'Use at most {MAX_NAME} characters.'
    if kind == 'circumstances' and category not in Category.values:
        errors['category'] = 'Choose the category this circumstance belongs to.'
    if not errors and _duplicate(model, name, category):
        errors['name'] = f'"{name}" is already in the list (names are not case-sensitive).'
    if not errors:
        try:
            with transaction.atomic():
                kwargs = {'name': name}
                if category:
                    kwargs['category'] = category
                obj = model.objects.create(**kwargs)
                audit.record(request.user, 'list_value_added', obj, {'list': kind}, target_type=kind)
        except IntegrityError:
            errors['name'] = f'"{name}" is already in the list.'
    if errors:
        context = _list_context(request, kind, errors, {'name': name, 'category': category or ''})
        if is_htmx(request):
            return render(request, 'admin_tools/list.html', context, status=422)
        return render(request, 'admin_tools/list.html', context, status=422)
    if not is_htmx(request):
        messages.success(request, f'"{name}" was added.')
        return redirect('reference_list', kind)
    response = render(request, 'admin_tools/list.html', _list_context(request, kind))
    return toast(response, f'"{name}" was added to {LIST_INFO[kind][0].lower()}.')


@portal_login_required
@require_action(Action.MANAGE_LISTS)
@require_POST
def reference_item(request, kind, pk):
    model = _model(kind)
    obj = get_object_or_404(model, pk=pk)
    action = request.POST.get('action', '')
    message, error = '', ''
    if action == 'rename':
        name = _clean_name(request.POST.get('name'))
        if not name:
            error = 'Enter a name.'
        elif len(name) > MAX_NAME:
            error = f'Use at most {MAX_NAME} characters.'
        elif _duplicate(model, name, getattr(obj, 'category', None) if kind == 'circumstances' else None, obj.pk):
            error = f'"{name}" is already in the list.'
        elif name != obj.name:
            old = obj.name
            try:
                with transaction.atomic():
                    obj.name = name
                    obj.save(update_fields=['name'])
                    audit.record(request.user, 'list_value_renamed', obj, {'list': kind, 'from': old, 'to': name},
                                 target_type=kind)
            except IntegrityError:
                error = f'"{name}" is already in the list.'
            else:
                message = f'Renamed "{old}" to "{name}". Existing claims show the new name.'
                queries.invalidate_counts()
        else:
            message = 'No change.'
    elif action in ('deactivate', 'activate'):
        active = action == 'activate'
        if obj.is_active != active:
            with transaction.atomic():
                obj.is_active = active
                obj.save(update_fields=['is_active'])
                audit.record(request.user, f'list_value_{action}d', obj, {'list': kind}, target_type=kind)
        message = (f'"{obj.name}" can be chosen again.' if active
                   else f'"{obj.name}" was deactivated. Old claims keep it; new claims cannot use it.')
    else:
        error = 'Unknown action.'

    if not is_htmx(request):
        (messages.error if error else messages.success)(request, error or message)
        return redirect('reference_list', kind)
    context = _list_context(request, kind)
    if error:
        context['item_errors'] = {obj.pk: error}
    response = render(request, 'admin_tools/_list_table.html', context, status=422 if error else 200)
    return toast(response, error or message, 'error' if error else 'success')


# ============================================================================
# Excel import
# ============================================================================
MAX_IMPORT_ROWS = 2000
MAX_IMPORT_BYTES = 5 * 1024 * 1024

COMMON_COLUMNS = ['category', 'name_of_insured', 'intimation_date', 'date_of_loss', 'circumstance', 'status',
                  'sub_status', 'handler', 'branch', 'underwriter', 'documented', 'date_fully_documented',
                  'closure_date', 'sum_insured', 'dv_amount', 'date_dv_issued', 'date_dv_returned', 'amount_paid',
                  'notes']
DETAIL_COLUMNS = {
    Category.MOTOR: ['registration_number', 'motor_class', 'assessor'],
    Category.NON_MOTOR: ['cover_type'],
    Category.CREDIT_LIFE: ['claim_trigger'],
}
ALL_DETAIL_COLUMNS = ['registration_number', 'motor_class', 'assessor', 'cover_type', 'claim_trigger']
TEMPLATE_COLUMNS = COMMON_COLUMNS + ALL_DETAIL_COLUMNS
DATE_COLUMNS = {'intimation_date', 'date_of_loss', 'date_fully_documented', 'closure_date', 'date_dv_issued',
                'date_dv_returned'}
MONEY_COLUMNS = {'sum_insured', 'dv_amount', 'amount_paid'}
CATEGORY_ALIASES = {}
for _value, _display in Category.choices:
    for alias in (_value, _display, _value.replace('_', ' '), _display.replace('-', ' ')):
        CATEGORY_ALIASES[alias.lower()] = _value
DETAIL_KEY = {Category.MOTOR: 'motor_details', Category.NON_MOTOR: 'non_motor_details',
              Category.CREDIT_LIFE: 'credit_life_details'}


def _label(column):
    return form_spec.FIELD_LABELS.get(column, column.replace('_', ' ').capitalize()) if hasattr(
        form_spec, 'FIELD_LABELS') else column


def _header_key(text):
    """'Name of insured' / 'name_of_insured' / ' NAME OF INSURED ' -> 'name_of_insured'."""
    key = '_'.join(str(text or '').strip().lower().replace('-', ' ').split())
    aliases = {'insured': 'name_of_insured', 'client': 'name_of_insured', 'reg_no': 'registration_number',
               'registration': 'registration_number', 'sub-status': 'sub_status', 'substatus': 'sub_status',
               'documented?': 'documented', 'trigger': 'claim_trigger', 'class': 'motor_class'}
    return aliases.get(key, key)


def _cell(value, column):
    if value is None:
        return ''
    if isinstance(value, datetime.datetime):
        value = value.date()
    if isinstance(value, datetime.date):
        return value.isoformat()
    if column == 'documented':
        return str(value).strip().lower() in ('yes', 'y', 'true', '1', 'x')
    if isinstance(value, bool):
        return 'yes' if value else ''
    if isinstance(value, float) and value.is_integer() and column not in MONEY_COLUMNS:
        value = int(value)
    if isinstance(value, (int, float, Decimal)):
        return str(value)
    text = ' '.join(str(value).split()) if column != 'notes' else str(value).strip()
    if column in DATE_COLUMNS and text:
        for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y', '%d.%m.%Y'):
            try:
                return datetime.datetime.strptime(text, fmt).date().isoformat()
            except ValueError:
                continue
    if column in MONEY_COLUMNS:
        text = text.replace(',', '')
    return text


def _row_payload(raw):
    """Spreadsheet row (dict) -> API payload, or (None, errors)."""
    category = CATEGORY_ALIASES.get(str(raw.get('category') or '').strip().lower())
    if category is None:
        return None, {'category': [f'"{raw.get("category") or ""}" is not a category. Use Motor, Non-Motor or '
                                   'Credit Life.']}
    payload = {'category': category}
    for column in COMMON_COLUMNS[1:]:
        value = raw.get(column, '')
        if column == 'documented':
            payload[column] = bool(value)
        elif value != '' or column in ('name_of_insured', 'status', 'sub_status'):
            payload[column] = value
    payload['notes'] = raw.get('notes', '') or ''
    detail = {}
    for column in DETAIL_COLUMNS[category]:
        value = raw.get(column, '')
        if value != '' or column != 'assessor':
            detail[column] = value if value != '' else ('' if column != 'assessor' else None)
    payload[DETAIL_KEY[category]] = detail
    return payload, None


def parse_workbook(fileobj):
    """Return (rows, file_error). rows = [{'row': n, 'data': payload, 'raw': {...}, 'errors': {...}}]."""
    import openpyxl
    try:
        workbook = openpyxl.load_workbook(fileobj, read_only=True, data_only=True)
    except Exception:
        return [], 'The file could not be read. Upload an .xlsx file saved from Excel.'
    sheet = workbook['Claims'] if 'Claims' in workbook.sheetnames else workbook.worksheets[0]
    rows_iter = sheet.iter_rows(values_only=True)
    try:
        header = next(rows_iter)
    except StopIteration:
        return [], 'The sheet is empty.'
    keys = [_header_key(h) for h in header]
    if 'category' not in keys or 'name_of_insured' not in keys:
        return [], 'The first row must contain the column headings from the template (at least Category and ' \
                   'Name of insured).'
    unknown = [str(h) for h, k in zip(header, keys) if h and k not in TEMPLATE_COLUMNS]
    out = []
    for index, values in enumerate(rows_iter, start=2):
        if values is None or all(v is None or str(v).strip() == '' for v in values):
            continue
        if len(out) >= MAX_IMPORT_ROWS:
            return [], f'The file has more than {MAX_IMPORT_ROWS} claims. Split it into smaller files.'
        raw = {}
        for key, value in zip(keys, values):
            if key in TEMPLATE_COLUMNS:
                raw[key] = _cell(value, key)
        payload, errors = _row_payload(raw)
        if errors is None:
            _, errors = services.validate_new_claim(payload)
        fields, general = form_spec.flatten_errors(errors) if errors else ({}, [])
        out.append({'row': index, 'data': payload or {}, 'insured': raw.get('name_of_insured', ''),
                    'category': (payload or {}).get('category', raw.get('category', '')),
                    'status': raw.get('status', ''),
                    'errors': [f'{form_spec.FIELD_LABELS.get(k, k)}: {v}' for k, v in fields.items()] + general})
    workbook.close()
    if not out:
        return [], 'No claims were found under the heading row.'
    if unknown:
        logger.info('Import ignored unknown columns: %s', unknown)
    return out, None


@portal_login_required
@require_action(Action.IMPORT)
@require_http_methods(['GET', 'POST'])
def claims_import(request):
    recent = ImportBatch.objects.filter(user=request.user).order_by('-created_at')[:10]
    if request.method == 'GET':
        return render(request, 'admin_tools/import.html', {'recent': recent, 'max_rows': MAX_IMPORT_ROWS})
    upload = request.FILES.get('file')
    error = None
    if upload is None:
        error = 'Choose an .xlsx file to upload.'
    elif not upload.name.lower().endswith('.xlsx'):
        error = 'Only .xlsx files are supported. In Excel use "Save as" → Excel Workbook (.xlsx).'
    elif upload.size > MAX_IMPORT_BYTES:
        error = 'The file is larger than 5 MB. Split it into smaller files.'
    rows = []
    if error is None:
        rows, error = parse_workbook(io.BytesIO(upload.read()))
    if error:
        return render(request, 'admin_tools/import.html', {'recent': recent, 'error': error,
                                                           'max_rows': MAX_IMPORT_ROWS}, status=422)
    error_count = sum(1 for r in rows if r['errors'])
    batch = ImportBatch.objects.create(user=request.user, file_name=upload.name[:200], rows=rows,
                                       valid_count=len(rows) - error_count, error_count=error_count)
    audit.record(request.user, 'import_uploaded', batch, {'rows': len(rows), 'errors': error_count},
                 target_type='import')
    return redirect('import_preview', batch.pk)


@portal_login_required
@require_action(Action.IMPORT)
@require_http_methods(['GET', 'POST'])
def import_preview(request, pk):
    batch = get_object_or_404(ImportBatch, pk=pk, user=request.user)
    only_errors = request.GET.get('errors') == '1'
    if request.method == 'POST':
        action = request.POST.get('action')
        if batch.state != ImportBatch.State.PREVIEW:
            messages.error(request, 'This import has already been confirmed or discarded.')
            return redirect('import_preview', batch.pk)
        if action == 'discard':
            batch.state = ImportBatch.State.DISCARDED
            batch.finished_at = timezone.now()
            batch.save(update_fields=['state', 'finished_at'])
            audit.record(request.user, 'import_discarded', batch, target_type='import')
            messages.info(request, 'The import was discarded. Nothing was saved.')
            return redirect('claims_import')
        if action == 'confirm':
            if batch.error_count:
                messages.error(request, 'Fix the rows with errors in the spreadsheet and upload it again. '
                                        'Nothing was saved.')
                return redirect('import_preview', batch.pk)
            failed = None
            try:
                with transaction.atomic():  # all rows or none
                    for row in batch.rows:
                        try:
                            services.create_claim(row['data'], request.user,
                                                  action=ClaimHistory.ActionType.IMPORTED)
                        except services.ServiceError as exc:
                            fields, general = form_spec.flatten_errors(exc.errors)
                            failed = (row['row'], '; '.join(list(fields.values()) + general))
                            raise
                    batch.state = ImportBatch.State.DONE
                    batch.created_count = len(batch.rows)
                    batch.finished_at = timezone.now()
                    batch.save(update_fields=['state', 'created_count', 'finished_at'])
                    audit.record(request.user, 'import_confirmed', batch, {'created': batch.created_count},
                                 target_type='import')
            except services.ServiceError:
                messages.error(request, f'Row {failed[0]} could not be saved ({failed[1]}). '
                                        'Nothing was imported; fix the row and upload the file again.')
                return redirect('import_preview', batch.pk)
            messages.success(request, f'{batch.created_count} claim{"s" if batch.created_count != 1 else ""} '
                                      'imported.')
            return redirect(f"{reverse('claims_list', args=['all'])}?status=all")
        messages.error(request, 'Unknown action.')
        return redirect('import_preview', batch.pk)
    rows = [r for r in batch.rows if r['errors']] if only_errors else batch.rows
    return render(request, 'admin_tools/import_preview.html', {'batch': batch, 'rows': rows,
                                                                'only_errors': only_errors})


@portal_login_required
@require_action(Action.IMPORT)
@require_GET
def import_template(request):
    """Blank template with the expected headings, an example row and the allowed values."""
    headers = [form_spec.FIELD_LABELS.get(c, c.replace('_', ' ').capitalize()) for c in TEMPLATE_COLUMNS]
    example = {
        'category': 'Motor', 'name_of_insured': 'Jane Example', 'intimation_date': timezone.localdate().isoformat(),
        'date_of_loss': timezone.localdate().isoformat(), 'status': 'Pending',
        'sub_status': 'Pending with underwriter', 'documented': 'No', 'sum_insured': '150000',
        'registration_number': 'KAA123A',
    }
    import xlsxwriter
    output = io.BytesIO()
    workbook = xlsxwriter.Workbook(output, {'strings_to_formulas': False, 'strings_to_urls': False})
    sheet = workbook.add_worksheet('Claims')
    head = workbook.add_format({'bold': True, 'bg_color': '#0F1F38', 'font_color': 'white'})
    for col, title in enumerate(headers):
        sheet.write_string(0, col, title, head)
        sheet.set_column(col, col, max(14, len(title) + 4))
        sheet.write_string(1, col, str(example.get(TEMPLATE_COLUMNS[col], '')))
    sheet.freeze_panes(1, 0)
    notes = workbook.add_worksheet('Instructions')
    lines = [
        'One claim per row on the "Claims" sheet. Delete the example row before importing.',
        'Dates: YYYY-MM-DD or DD/MM/YYYY. Amounts: numbers without currency symbols.',
        'Category: Motor, Non-Motor or Credit Life. Fill only the columns for that category:',
        '  Motor -> Registration number, Motor class, Assessor (optional)',
        '  Non-Motor -> Cover type;  Credit Life -> Claim trigger',
        'Status: Pending (sub-status Pending with underwriter / Pending with client) or',
        '        Closed (sub-status Paid / Rejected, and a closure date).',
        'Branch, handler, underwriter, circumstance and the category lists must match the values on the',
        '"Allowed values" sheet (they are not case-sensitive).',
        f'At most {MAX_IMPORT_ROWS} rows and 5 MB per file. Nothing is saved until you confirm the preview.',
    ]
    for i, line in enumerate(lines):
        notes.write_string(i, 0, line)
    notes.set_column(0, 0, 110)
    allowed = workbook.add_worksheet('Allowed values')
    options = {}
    for category in Category.values:
        opts = form_spec.options_for(category)
        options.setdefault('Branch', opts['branch'])
        options.setdefault('Handler', opts['handler'])
        options.setdefault('Underwriter', opts['underwriter'])
        options[f'Circumstance ({Category(category).label})'] = opts['circumstance']
        options.setdefault('Motor class', opts['motor_class'])
        options.setdefault('Assessor', opts['assessor'])
        options.setdefault('Cover type', opts['cover_type'])
        options.setdefault('Claim trigger', opts['claim_trigger'])
    for col, (title, values) in enumerate(options.items()):
        allowed.write_string(0, col, title, head)
        allowed.set_column(col, col, 32)
        for row, value in enumerate(values, start=1):
            allowed.write_string(row, col, value)
    workbook.close()
    output.seek(0)
    return FileResponse(output, as_attachment=True, filename='claims_import_template.xlsx',
                        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


__all__ = ['reference_lists', 'reference_list', 'reference_item', 'claims_import', 'import_template',
           'import_preview', 'parse_workbook', 'json', 'HttpResponse', 'trigger', 'Circumstance']
