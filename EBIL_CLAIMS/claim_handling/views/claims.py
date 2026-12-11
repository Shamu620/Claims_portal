"""Claims pages: one list template + one drawer for every category."""
import logging

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from core.models import UserPreference
from core.permissions import Action, can, require_action

from .. import exports, form_spec, queries, services
from ..models import (
    DETAIL_RELATION,
    Branch,
    Category,
    Claim,
    ClaimHistory,
    ExportJob,
    Handler,
    Status,
    SubStatus,
    Underwriter,
)
from ..tasks import run_export
from .common import empty, is_htmx, portal_login_required, toast, trigger, wants_partial

logger = logging.getLogger(__name__)


# ============================================================================
# List
# ============================================================================
def _visible_columns(user, config):
    prefs = UserPreference.for_user(user)
    chosen = (prefs.get('columns') or {}).get(config.slug)
    if isinstance(chosen, list):
        cols = tuple(c for c in chosen if c in config.all_columns)
        if cols:
            return cols, prefs
    return config.columns, prefs


def _sort_links(params, columns):
    current = params.sort
    out = []
    for key in columns:
        col = queries.COLUMNS[key]
        if not col.sort:
            out.append({'col': col, 'sort': None, 'aria': None})
            continue
        if current == col.sort:
            nxt, aria = f'-{col.sort}', 'ascending'
        elif current == f'-{col.sort}':
            nxt, aria = col.sort, 'descending'
        else:
            first_desc = col.kind in ('days', 'money', 'number') or col.sort in ('closure_date',)
            nxt, aria = (f'-{col.sort}' if first_desc else col.sort), None
        # days_pending descending means oldest first; show arrows consistently.
        out.append({'col': col, 'sort': nxt, 'aria': aria})
    return out


def _filter_options(params):
    def names(model, current):
        values = list(model.objects.active().values_list('name', flat=True))
        if current and current not in values:
            values.append(current)
        return values
    sub_choices = list(SubStatus.values)
    if params.status == Status.PENDING:
        sub_choices = [SubStatus.WITH_UNDERWRITER.value, SubStatus.WITH_CLIENT.value]
    elif params.status == Status.CLOSED:
        sub_choices = [SubStatus.PAID.value, SubStatus.REJECTED.value]
    return {
        'handlers': names(Handler, params.handler),
        'branches': names(Branch, params.branch),
        'underwriters': names(Underwriter, params.underwriter),
        'sub_statuses': sub_choices,
        'categories': Category.choices,
    }


FILTER_LABELS = {'status': 'Status', 'category': 'Category', 'handler': 'Handler', 'branch': 'Branch',
                 'underwriter': 'Underwriter', 'sub_status': 'Sub-status', 'q': 'Search', 'date_from': 'From',
                 'date_to': 'To', 'age': 'Age', 'mine': 'Assigned'}
AGE_LABELS = {'ok': '0–10 days', 'warn': '11–15 days', 'over': 'Over 15 days'}


def _chips(params, config, get=None):
    chips = []
    for key, value in params.active_filters.items():
        if key == 'category' and config.category:
            continue
        label = value
        if key == 'age':
            label = AGE_LABELS.get(value, value)
        elif key == 'mine':
            label = 'To me'
        elif key == 'category':
            label = dict(Category.choices).get(value, value)
        elif key == 'status' and value == 'all':
            label = 'All statuses'
        remove = get.copy() if get is not None else None
        if remove is not None:
            for k in (key, 'after', 'before', 'offset', 'open'):
                remove.pop(k, None)
            if key == 'status':
                remove['status'] = 'Pending'
        chips.append({'key': key, 'label': FILTER_LABELS.get(key, key), 'value': label,
                      'remove_qs': ('?' + remove.urlencode()) if remove else ''})
    return chips


def _list_context(request, config, default_status='Pending'):
    columns, prefs = _visible_columns(request.user, config)
    params = queries.ListParams.from_request(request.GET, config, default_status=default_status,
                                             default_page_size=prefs.get('page_size'))
    qs = queries.filtered_queryset(params, request.user)
    page = queries.paginate(params, qs, queries.values_for(columns), request.user)
    size = params.page_size
    pager = {
        'has_next': page.next_cursor is not None,
        'has_prev': page.prev_cursor is not None,
        'next_after': page.next_cursor if page.uses_keyset else None,
        'prev_before': page.prev_cursor if page.uses_keyset else None,
        'next_offset': page.offset + size,
        'prev_offset': max(page.offset - size, 0) or None,
    }
    return {
        'pager': pager,
        'config': config,
        'params': params,
        'columns': columns,
        'column_objs': [queries.COLUMNS[c] for c in columns],
        'sort_links': _sort_links(params, columns),
        'all_columns': [queries.COLUMNS[c] for c in config.all_columns],
        'page': page,
        'chips': _chips(params, config, request.GET),
        'options': _filter_options(params),
        'page_sizes': queries.PAGE_SIZES,
        'can_bulk': can(request.user, Action.BULK),
        'can_create': can(request.user, Action.CREATE),
        'can_export': can(request.user, Action.EXPORT),
        'list_url': request.path,
        'has_handler_profile': Handler.objects.filter(user=request.user).exists(),
    }


@portal_login_required
@require_action(Action.VIEW)
@require_GET
def claims_list(request, slug):
    config = queries.LISTS.get(slug)
    if config is None:
        raise Http404('Unknown claims list')
    try:
        context = _list_context(request, config)
    except queries.ListParamsError:
        params = request.GET.copy()
        for key in ('after', 'before', 'offset'):
            params.pop(key, None)
        return redirect(f'{request.path}?{params.urlencode()}')

    if wants_partial(request, 'table-region'):
        return render(request, 'claims/_table.html', context)

    context['counts'] = queries.pending_category_counts()
    open_id = request.GET.get('open', '')
    if open_id.isdigit():
        claim = _claim_for_drawer(int(open_id))
        if claim is not None:
            context.update(_detail_context(request, claim))
            context['drawer_autoopen'] = True
    return render(request, 'claims/list.html', context)


@portal_login_required
@require_action(Action.VIEW)
@require_GET
def legal_claims_page(request):
    return render(request, 'claims/legal.html', {'counts': queries.pending_category_counts()})


# ============================================================================
# Drawer: view / edit / history
# ============================================================================
def _claim_for_drawer(pk):
    claim = (Claim.objects.with_days_pending().with_refs()
             .select_related('motor_details__motor_class', 'motor_details__assessor',
                             'non_motor_details__cover_type', 'credit_life_details__claim_trigger',
                             'created_by', 'updated_by')
             .filter(pk=pk).first())
    return claim


def _last_change(claim):
    return claim.history.select_related('user').first()


def _detail_context(request, claim, tab='details'):
    sections = form_spec.sections_for(claim.category)
    values = form_spec.values_from_claim(claim)
    return {
        'claim': claim,
        'tab': tab,
        'sections': sections,
        'values': values,
        'last_change': _last_change(claim),
        'can_edit': can(request.user, Action.EDIT),
        'can_delete': can(request.user, Action.DELETE),
        'can_reopen': can(request.user, Action.REOPEN),
    }


def _render_drawer(request, template, context, status=200):
    if is_htmx(request) and request.headers.get('HX-Boosted') != 'true':
        return render(request, template, context, status=status)
    # No JS / opened in a new tab: a full page showing the same panel.
    context['page_template'] = template
    return render(request, 'claims/detail_page.html', context, status=status)


@portal_login_required
@require_action(Action.VIEW)
@require_GET
def claim_detail(request, pk):
    claim = _claim_for_drawer(pk)
    if claim is None:
        raise Http404('Claim not found')
    tab = request.GET.get('tab', 'details')
    context = _detail_context(request, claim, tab if tab in ('details', 'history') else 'details')
    if context['tab'] == 'history':
        context['history'] = _grouped_history(claim)
    return _render_drawer(request, 'claims/_drawer.html', context)


def _grouped_history(claim):
    groups, index = [], {}
    for entry in claim.history.all()[:500]:
        key = entry.change_id
        if key not in index:
            index[key] = {'action': entry.get_action_display(), 'action_key': entry.action,
                          'user': entry.user_display or 'system', 'when': entry.created_at, 'reason': entry.reason,
                          'changes': []}
            groups.append(index[key])
        if entry.field:
            index[key]['changes'].append(entry)
    return groups


def _edit_context(request, claim, values=None, errors=None, general=None, conflict=False):
    context = _detail_context(request, claim, 'edit')
    current = form_spec.values_from_claim(claim)
    context.update({
        'values': values or current,
        'initial': current,
        'errors': errors or {},
        'general_errors': general or [],
        'conflict': conflict,
        'options': form_spec.options_for(claim.category, {**current, **(values or {})}),
        'sub_status_map': form_spec.sub_status_map(),
        'expected_updated_at': claim.updated_at.isoformat(),
    })
    return context


@portal_login_required
@require_action(Action.EDIT)
@require_http_methods(['GET', 'POST'])
def claim_edit(request, pk):
    claim = _claim_for_drawer(pk)
    if claim is None:
        raise Http404('Claim not found')
    if request.method == 'GET':
        return _render_drawer(request, 'claims/_drawer.html', _edit_context(request, claim))

    payload = form_spec.payload_from_post(request.POST, claim.category)
    payload.pop('category', None)
    try:
        services.update_claim(pk, payload, request.user,
                              expected_updated_at=request.POST.get('expected_updated_at') or None,
                              reason=request.POST.get('reason', ''))
    except services.Conflict as exc:
        fresh = _claim_for_drawer(pk)
        context = _edit_context(request, fresh, values=_posted_values(request.POST, claim), conflict=True)
        context['general_errors'] = [exc.message]
        return _render_drawer(request, 'claims/_drawer.html', context, status=409)
    except services.ValidationFailed as exc:
        fields, general = form_spec.flatten_errors(exc.errors)
        context = _edit_context(request, claim, values=_posted_values(request.POST, claim), errors=fields,
                                general=general)
        return _render_drawer(request, 'claims/_drawer.html', context, status=422)
    except services.NotAllowed as exc:
        context = _edit_context(request, claim, values=_posted_values(request.POST, claim), general=[exc.message])
        return _render_drawer(request, 'claims/_drawer.html', context, status=422)

    claim = _claim_for_drawer(pk)
    if not is_htmx(request):
        return redirect(f"{reverse('claim_detail', args=[pk])}?saved=1")
    response = render(request, 'claims/_drawer.html', {**_detail_context(request, claim), 'just_saved': True})
    return trigger(toast(response, f'Claim #{pk} saved.'), claimSaved={'id': pk}, **{'claims:refresh': True})


def _posted_values(post, claim):
    values = form_spec.values_from_claim(claim)
    for name, spec in form_spec.ALL_SPECS.items():
        if spec.kind == 'checkbox':
            if f'_present_{name}' in post:
                values[name] = post.get(name) in ('on', 'true', '1')
        elif name in post:
            values[name] = post.get(name, '')
    values['reason'] = post.get('reason', '')
    return values


@portal_login_required
@require_action(Action.VIEW)
@require_GET
def claim_history(request, pk):
    claim = _claim_for_drawer(pk)
    if claim is None:
        raise Http404('Claim not found')
    context = _detail_context(request, claim, 'history')
    context['history'] = _grouped_history(claim)
    return _render_drawer(request, 'claims/_drawer.html', context)


@portal_login_required
@require_action(Action.VIEW)
@require_GET
def claim_print(request, pk):
    claim = _claim_for_drawer(pk)
    if claim is None:
        raise Http404('Claim not found')
    context = _detail_context(request, claim)
    context['history'] = _grouped_history(claim)[:10]
    return render(request, 'claims/print.html', context)


@portal_login_required
@require_action(Action.DELETE)
@require_POST
def claim_delete(request, pk):
    try:
        services.soft_delete_claim(pk, request.user, reason=request.POST.get('reason', ''))
    except services.ServiceError as exc:
        return JsonResponse(exc.errors, status=exc.status_code)
    if not is_htmx(request):
        return redirect('claims_list', 'all')
    response = HttpResponse('')
    return trigger(toast(response, f'Claim #{pk} was deleted. An administrator can restore it from the admin.'),
                   closeDrawer=True, **{'claims:refresh': True})


# ============================================================================
# New claim
# ============================================================================
def _new_context(request, category, values=None, errors=None, general=None):
    category = category if category in Category.values else ''
    values = values or form_spec.default_values(request.user, category)
    return {
        'category': category,
        'categories': Category.choices,
        'sections': form_spec.sections_for(category) if category else [],
        'values': values,
        'initial': {},
        'errors': errors or {},
        'general_errors': general or [],
        'options': form_spec.options_for(category, values) if category else {},
        'sub_status_map': form_spec.sub_status_map(),
        'can_close': can(request.user, Action.CLOSE),
        'add_another': values.get('_add_another', False) if isinstance(values, dict) else False,
    }


@portal_login_required
@require_action(Action.CREATE)
@require_http_methods(['GET', 'POST'])
def claim_new(request):
    if request.method == 'GET':
        category = request.GET.get('category', '')
        return _render_drawer(request, 'claims/_new.html', _new_context(request, category))

    category = request.POST.get('category', '')
    if category not in Category.values:
        context = _new_context(request, '', general=['Please choose a category first.'])
        return _render_drawer(request, 'claims/_new.html', context, status=422)
    payload = form_spec.payload_from_post(request.POST, category)
    add_another = request.POST.get('add_another') == 'on'
    try:
        claim = services.create_claim(payload, request.user)
    except services.ServiceError as exc:
        fields, general = form_spec.flatten_errors(exc.errors)
        values = {name: request.POST.get(name, '') for name in form_spec.ALL_SPECS}
        values['documented'] = request.POST.get('documented') == 'on'
        values['_add_another'] = add_another
        context = _new_context(request, category, values=values, errors=fields, general=general)
        return _render_drawer(request, 'claims/_new.html', context, status=422)

    open_url = f"{reverse('claims_list', args=[queries.CATEGORY_SLUG[category]])}?open={claim.pk}"
    actions = [{'label': 'Open', 'href': open_url}]
    if not is_htmx(request):
        return redirect(open_url)
    if add_another:
        keep = form_spec.default_values(request.user, category)
        for name in ('handler', 'branch', 'underwriter', 'intimation_date', 'status'):
            keep[name] = request.POST.get(name, keep.get(name, ''))
        keep['_add_another'] = True
        response = render(request, 'claims/_new.html', _new_context(request, category, values=keep))
    else:
        actions.append({'label': 'Add another', 'href': f"{reverse('claim_new')}?category={category}"})
        response = render(request, 'claims/_drawer.html', {**_detail_context(request, _claim_for_drawer(claim.pk)),
                                                           'just_saved': True})
    return trigger(toast(response, f'Claim #{claim.pk} created.', actions=actions),
                   claimSaved={'id': claim.pk}, **{'claims:refresh': True})


@portal_login_required
@require_action(Action.VIEW)
@require_GET
def claim_duplicates(request):
    exclude = request.GET.get('exclude')
    dupes = services.possible_duplicates(
        registration_number=request.GET.get('registration_number'),
        name_of_insured=request.GET.get('name_of_insured'),
        date_of_loss=request.GET.get('date_of_loss') or None,
        exclude_id=int(exclude) if exclude and exclude.isdigit() else None,
    ) if _valid_date_or_blank(request.GET.get('date_of_loss')) else []
    return render(request, 'claims/_duplicates.html', {'duplicates': dupes})


def _valid_date_or_blank(value):
    import datetime
    if not value:
        return True
    try:
        datetime.date.fromisoformat(value)
        return True
    except ValueError:
        return False


# ============================================================================
# Bulk actions
# ============================================================================
@portal_login_required
@require_POST
def claims_bulk(request):
    action = request.POST.get('action', '')
    ids = request.POST.getlist('ids')
    if action == 'export':
        if not can(request.user, Action.EXPORT):
            return JsonResponse({'error': 'Your account cannot export data.'}, status=403)
        clean = [int(i) for i in ids if str(i).isdigit()][:services.MAX_BULK]
        qs = Claim.objects.filter(pk__in=clean)
        content, _ = exports.claims_workbook(qs, '')
        return _xlsx(content, exports.file_name('Selected_Claims'))
    if not can(request.user, Action.BULK):
        return JsonResponse({'error': 'Only administrators can use bulk actions.'}, status=403)
    value = request.POST.get('value', '')
    if action == 'assign':
        updated, failed = services.bulk_assign_handler(ids, value, request.user)
        verb = f'assigned to {value}'
    elif action == 'sub_status':
        updated, failed = services.bulk_change_sub_status(ids, value, request.user)
        verb = f'moved to "{value}"'
    else:
        return JsonResponse({'error': 'Unknown bulk action.'}, status=400)
    response = HttpResponse(status=204)
    if failed:
        first = failed[0]
        fields, general = form_spec.flatten_errors(first['errors'])
        detail = '; '.join(list(fields.values()) + general)[:300]
        return toast(response, f'Nothing was changed: claim #{first["id"]} could not be updated ({detail}).',
                     type='error', title='Bulk update failed')
    return trigger(toast(response, f'{updated} claim{"s" if updated != 1 else ""} {verb}.'),
                   **{'claims:refresh': True, 'claims:clearSelection': True})


# ============================================================================
# Global search (top bar)
# ============================================================================
@portal_login_required
@require_action(Action.VIEW)
@require_GET
def global_search(request):
    q = ' '.join((request.GET.get('q') or '').split())[:100]
    results = []
    if len(q) >= 2 or q.isdigit():
        params = queries.ListParams(status='all', q=q)
        results = list(queries.filtered_queryset(params).with_days_pending()
                       .select_related('motor_details', 'handler')
                       .order_by('-status', '-intimation_date')[:8])
    return render(request, 'claims/_search_results.html', {'q': q, 'results': results,
                                                            'slug_for': queries.CATEGORY_SLUG})


# ============================================================================
# Exports ("what I see is what I download")
# ============================================================================
def _xlsx(content, name):
    import io
    return FileResponse(io.BytesIO(content), as_attachment=True, filename=name,
                        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


EXPORT_DEFAULT_STATUS = {'all': 'Pending'}


@portal_login_required
@require_action(Action.EXPORT)
@require_http_methods(['GET', 'POST'])
def claims_export(request):
    """GET ?probe=1 -> {count, async}; GET -> file (small) or "preparing" page;
    POST -> create a background job (JSON {job})."""
    source = request.GET if request.method == 'GET' else request.POST
    slug = source.get('list', 'all')
    config = queries.LISTS.get(slug, queries.LISTS['all'])
    default_status = source.get('default_status', 'Pending')
    if default_status not in ('Pending', 'Closed', 'all'):
        default_status = 'Pending'
    query = source.copy()
    for key in ('probe', 'list', 'default_status', 'csrfmiddlewaretoken', 'after', 'before', 'offset'):
        query.pop(key, None)
    params = queries.ListParams.from_request(query, config, default_status=default_status)
    qs = queries.filtered_queryset(params, request.user)
    count, _ = queries.count_for(params, qs, request.user)
    is_async = count > settings.SYNC_EXPORT_MAX_ROWS
    prefix = f"{config.title.replace(' ', '_')}_{params.status if params.status != 'all' else 'All'}_Claims"

    if request.method == 'GET' and source.get('probe'):
        return JsonResponse({'count': count, 'async': is_async})
    if request.method == 'GET' and not is_async:
        try:
            content, _ = exports.claims_workbook(qs, params.category)
        except Exception:
            logger.exception('Export failed')
            return render(request, '500.html', status=500)
        return _xlsx(content, exports.file_name(prefix))

    job = ExportJob.objects.create(user=request.user, query={'qs': query.urlencode(), 'prefix': prefix,
                                                              'default_status': default_status})
    run_export.enqueue(str(job.pk))
    if request.method == 'POST' or request.headers.get('Accept', '').startswith('application/json'):
        return JsonResponse({'job': str(job.pk), 'count': count,
                             'status_url': reverse('export_status', args=[job.pk])}, status=202)
    return redirect('export_status', job.pk)


@portal_login_required
@require_GET
def export_status(request, job_id):
    job = get_object_or_404(ExportJob, pk=job_id, user=request.user)
    data = {'state': job.state, 'rows': job.row_count, 'file_name': job.file_name, 'error': job.error,
            'download_url': reverse('export_download', args=[job.pk]) if job.state == ExportJob.State.DONE else None}
    if request.headers.get('Accept', '').startswith('application/json') or is_htmx(request):
        return JsonResponse(data)
    return render(request, 'claims/export_status.html', {'job': job, **data})


@portal_login_required
@require_GET
def export_download(request, job_id):
    job = get_object_or_404(ExportJob, pk=job_id, user=request.user, state=ExportJob.State.DONE)
    if not job.file:
        raise Http404('File not available')
    return FileResponse(job.file.open('rb'), as_attachment=True, filename=job.file_name,
                        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


__all__ = ['claims_list', 'legal_claims_page', 'claim_detail', 'claim_edit', 'claim_history', 'claim_print',
           'claim_delete', 'claim_new', 'claim_duplicates', 'claims_bulk', 'global_search', 'claims_export',
           'export_status', 'export_download', 'DETAIL_RELATION', 'ClaimHistory', 'empty']
