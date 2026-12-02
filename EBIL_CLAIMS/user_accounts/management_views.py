"""User management (admins): users table, side-drawer editor, account actions.

Every change is written to the audit log. Users are never hard-deleted:
"Deactivate" is reversible, "Delete" is a soft delete (hidden + disabled).
"""
import json
import logging
import secrets
import string
from datetime import timedelta

from django.contrib.auth import password_validation
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from claim_handling.models import Branch, Handler
from core import audit
from core.models import AuditLog
from core.permissions import Action, Allows, Role, require_action
from user_accounts import serializers
from user_accounts.models import MoreUserDetails

logger = logging.getLogger(__name__)

TEMPORARY_PASSWORD_LIFETIME = timedelta(hours=24)


def _login_required(view):
    from django.contrib.auth.decorators import login_required
    return login_required(view, login_url='login_page')


def _is_htmx(request):
    return request.headers.get('HX-Request') == 'true'


def _trigger(response, **events):
    existing = response.get('HX-Trigger')
    data = json.loads(existing) if existing else {}
    data.update(events)
    response['HX-Trigger'] = json.dumps(data)
    return response


def _toast(response, message, kind='success'):
    return _trigger(response, toast={'type': kind, 'message': message})


# ============================================================================
# Helpers
# ============================================================================
def _details(user):
    try:
        return user.more_user_details
    except MoreUserDetails.DoesNotExist:
        return None


def _role(user):
    d = _details(user)
    return d.role if d else None


def user_status(user):
    """(key, label, tone) for the status chip."""
    d = _details(user)
    if d is not None and d.deleted_at:
        return 'deleted', 'Deleted', 'danger'
    if not user.is_active:
        return 'inactive', 'Deactivated', 'neutral'
    if d is not None and d.must_change_password:
        return 'must_change', 'Must change password', 'warning'
    if user.last_login is None:
        return 'never', 'Never logged in', 'info'
    return 'active', 'Active', 'success'


def _display(user):
    return f'{user.first_name} {user.last_name}'.strip() or user.username


def _visible_users():
    return User.objects.exclude(more_user_details__deleted_at__isnull=False)


def _guard_self_and_last_admin(actor, target, verb):
    if target.pk == actor.pk:
        return f'You cannot {verb} your own account.'
    if _role(target) == Role.ADMIN and not serializers.other_admins_exist(target):
        return f'You cannot {verb} the last administrator.'
    return None


def _generate_temporary_password(user):
    alphabet = string.ascii_letters + string.digits + '!#$%&*+-=?@^_'
    for _ in range(20):
        candidate = ''.join(secrets.choice(alphabet) for _ in range(12))
        try:
            password_validation.validate_password(candidate, user=user)
            return candidate
        except DjangoValidationError:
            continue
    return secrets.token_urlsafe(12)


def issue_temporary_password(user, actor):
    """Email a new temporary password FIRST; only if the email was sent is the
    password changed (so a mail failure never locks anyone out).
    Returns (ok, message)."""
    if not user.email:
        return False, 'This user has no email address. Add one first.'
    temporary = _generate_temporary_password(user)
    try:
        send_mail(
            subject='Your temporary Claims Portal password',
            message=(f'Hello {user.first_name},\n\n'
                     'An administrator has reset the password for your Claims portal account.\n'
                     f'Your temporary password is: {temporary}\n'
                     'It is valid for 24 hours. Sign in with your username or email and this password; '
                     'you will then be asked to choose a new one.\n\n'
                     'If you did not expect this, contact your administrator.\n\nClaims Portal Support'),
            from_email=None, recipient_list=[user.email], fail_silently=False)
    except Exception:
        logger.exception('Failed to send the reset-password email')
        return False, 'The email could not be sent, so the password was NOT changed. Please try again later.'
    with transaction.atomic():
        user.set_password(temporary)
        user.save(update_fields=['password'])
        MoreUserDetails.objects.filter(details=user).update(
            must_change_password=True, temporary_password_expires_at=timezone.now() + TEMPORARY_PASSWORD_LIFETIME)
        audit.record(actor, 'password_reset', user, target_type='user')
    return True, f'A temporary password was emailed to {user.email}.'


def _set_active(actor, user, active):
    with transaction.atomic():
        user.is_active = active
        user.save(update_fields=['is_active'])
        audit.record(actor, 'reactivated' if active else 'deactivated', user, target_type='user')


def _soft_delete(actor, user):
    with transaction.atomic():
        user.is_active = False
        user.save(update_fields=['is_active'])
        details, _ = MoreUserDetails.objects.get_or_create(
            details=user, defaults={'role': Role.VIEWER, 'pf': f'DEL{user.pk}'[:10]})
        details.deleted_at = timezone.now()
        details.save(update_fields=['deleted_at'])
        Handler.objects.filter(user=user).update(user=None)
        audit.record(actor, 'deleted', user, target_type='user')


def _link_handler(actor, user, handler_id):
    """Link (or unlink) the handler profile of `user`. Returns an error message or None."""
    current = Handler.objects.filter(user=user).first()
    if not handler_id:
        if current:
            current.user = None
            current.save(update_fields=['user'])
            audit.record(actor, 'handler_unlinked', user, {'handler': current.name}, target_type='user')
        return None
    handler = Handler.objects.filter(pk=handler_id).first()
    if handler is None:
        return 'That handler does not exist.'
    if handler.user_id and handler.user_id != user.pk:
        return f'{handler.name} is already linked to another user.'
    if current and current.pk != handler.pk:
        current.user = None
        current.save(update_fields=['user'])
    if handler.user_id != user.pk:
        handler.user = user
        handler.save(update_fields=['user'])
        audit.record(actor, 'handler_linked', user, {'handler': handler.name}, target_type='user')
    return None


# ============================================================================
# Pages
# ============================================================================
STATUS_FILTERS = (('', 'All statuses'), ('active', 'Active'), ('must_change', 'Must change password'),
                  ('never', 'Never logged in'), ('inactive', 'Deactivated'))


def _filtered_users(request):
    qs = _visible_users().select_related('more_user_details', 'more_user_details__branch')
    q = ' '.join((request.GET.get('q') or '').split())[:100]
    if q:
        qs = qs.filter(Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(username__icontains=q)
                       | Q(email__icontains=q) | Q(more_user_details__pf__icontains=q))
    role = request.GET.get('role', '')
    if role in Role.values:
        qs = qs.filter(more_user_details__role=role)
    st = request.GET.get('status', '')
    if st == 'active':
        qs = qs.filter(is_active=True, last_login__isnull=False, more_user_details__must_change_password=False)
    elif st == 'must_change':
        qs = qs.filter(is_active=True, more_user_details__must_change_password=True)
    elif st == 'never':
        qs = qs.filter(is_active=True, last_login__isnull=True)
    elif st == 'inactive':
        qs = qs.filter(is_active=False)
    return qs.order_by('first_name', 'last_name', 'id'), {'q': q, 'role': role, 'status': st}


@_login_required
@require_action(Action.MANAGE_USERS)
@require_GET
def user_management_page(request):
    users, filters = _filtered_users(request)
    rows = [{'user': u, 'details': _details(u), 'status': user_status(u)} for u in users[:500]]
    visible = _visible_users()
    counts = {
        'total': visible.count(),
        'admins': visible.filter(more_user_details__role=Role.ADMIN).count(),
        'sub_admins': visible.filter(more_user_details__role=Role.SUB_ADMIN).count(),
        'viewers': visible.filter(more_user_details__role=Role.VIEWER).count(),
        'inactive': visible.filter(is_active=False).count(),
    }
    context = {'rows': rows, 'filters': filters, 'counts': counts, 'roles': Role.choices,
               'status_filters': STATUS_FILTERS}
    if _is_htmx(request) and request.headers.get('HX-Target') == 'users-region' \
            and request.headers.get('HX-Boosted') != 'true':
        return render(request, 'users/_table.html', context)
    open_id = request.GET.get('open', '')
    if open_id.isdigit():
        user = _visible_users().filter(pk=int(open_id)).first()
        if user is not None:
            context.update(_drawer_context(request, user))
            context['drawer_autoopen'] = True
    return render(request, 'user_management.html', context)


def _drawer_context(request, user, values=None, errors=None, general=None):
    d = _details(user)
    handler = Handler.objects.filter(user=user).first()
    values = values or {
        'first_name': user.first_name, 'last_name': user.last_name, 'email': user.email,
        'role': d.role if d else '', 'pf': d.pf if d else '',
        'branch': d.branch.name if d and d.branch_id else '', 'handler': handler.pk if handler else '',
    }
    return {
        'target': user,
        'target_details': d,
        'target_status': user_status(user),
        'values': values,
        'errors': errors or {},
        'general_errors': general or [],
        'roles': Role.choices,
        'branches': list(Branch.objects.active().values_list('name', flat=True)),
        'handlers': list(Handler.objects.active().filter(Q(user__isnull=True) | Q(user=user))
                         .values_list('pk', 'name')),
        'is_self': user.pk == request.user.pk,
        'activity': AuditLog.objects.filter(target_type='user', target_id=str(user.pk))[:10],
        'mode': 'edit',
    }


def _flatten(errors):
    fields, general = {}, []
    for key, value in (errors or {}).items():
        if isinstance(value, dict):
            f, g = _flatten(value)
            fields.update(f)
            general += g
        elif key in ('non_field_errors', 'error', 'detail', 'username'):
            general += [str(v) for v in (value if isinstance(value, list) else [value])]
        else:
            fields[key] = ' '.join(str(v) for v in value) if isinstance(value, list) else str(value)
    return fields, general


class _HandlerLinkError(Exception):
    pass


def _posted(request):
    p = request.POST
    return {k: (p.get(k) or '').strip() for k in ('first_name', 'last_name', 'email', 'role', 'pf', 'branch',
                                                  'handler', 'password')}


def _payload(values, include_password=False):
    data = {'first_name': values['first_name'], 'last_name': values['last_name'], 'email': values['email'],
            'more_user_details': {'role': values['role'], 'pf': values['pf'], 'branch': values['branch'] or None}}
    if include_password:
        data['password'] = values['password']
    return data


@_login_required
@require_action(Action.MANAGE_USERS)
@require_http_methods(['GET', 'POST'])
def user_drawer(request, user_id):
    user = _visible_users().select_related('more_user_details').filter(pk=user_id).first()
    if user is None:
        raise Http404('User not found')
    if request.method == 'GET':
        return _render_drawer(request, 'users/_drawer.html', _drawer_context(request, user))

    values = _posted(request)
    old_role = _role(user)
    serializer = serializers.UserDetailsSerializer(user, data=_payload(values), partial=True)
    if not serializer.is_valid():
        fields, general = _flatten(serializer.errors)
        return _render_drawer(request, 'users/_drawer.html',
                              _drawer_context(request, user, values, fields, general), status=422)
    try:
        with transaction.atomic():  # profile + handler link are saved together or not at all
            serializer.save()
            error = _link_handler(request.user, user,
                                  int(values['handler']) if values['handler'].isdigit() else None)
            if error:
                raise _HandlerLinkError(error)
            user.refresh_from_db()
            new_role = _role(user)
            audit.record(request.user, 'updated', user, {'fields': sorted(k for k in values if k != 'password')},
                         target_type='user')
            if old_role != new_role:
                audit.record(request.user, 'role_changed', user, {'from': old_role, 'to': new_role},
                             target_type='user')
    except _HandlerLinkError as exc:
        user = User.objects.get(pk=user.pk)  # discard the rolled-back in-memory changes
        return _render_drawer(request, 'users/_drawer.html',
                              _drawer_context(request, user, values, {'handler': str(exc)}), status=422)
    response = _render_drawer(request, 'users/_drawer.html', {**_drawer_context(request, user), 'just_saved': True})
    return _trigger(_toast(response, f'{_display(user)} was updated.'), **{'users:refresh': True})


@_login_required
@require_action(Action.MANAGE_USERS)
@require_http_methods(['GET', 'POST'])
def user_new(request):
    blank = {'first_name': '', 'last_name': '', 'email': '', 'role': Role.SUB_ADMIN, 'pf': '', 'branch': '',
             'handler': '', 'password': ''}
    context = {'values': blank, 'errors': {}, 'general_errors': [], 'roles': Role.choices, 'mode': 'new',
               'branches': list(Branch.objects.active().values_list('name', flat=True)),
               'handlers': list(Handler.objects.active().filter(user__isnull=True).values_list('pk', 'name'))}
    if request.method == 'GET':
        return _render_drawer(request, 'users/_new.html', context)
    values = _posted(request)
    if request.POST.get('generate') == 'on' or not values['password']:
        values['password'] = _generate_temporary_password(User(first_name=values['first_name'],
                                                                last_name=values['last_name'],
                                                                email=values['email']))
        generated = True
    else:
        generated = False
    serializer = serializers.UserDetailsSerializer(data=_payload(values, include_password=True),
                                                   context={'created_by': request.user})
    if not serializer.is_valid():
        fields, general = _flatten(serializer.errors)
        values['password'] = '' if generated else values['password']
        return _render_drawer(request, 'users/_new.html', {**context, 'values': values, 'errors': fields,
                                                            'general_errors': general}, status=422)
    try:
        with transaction.atomic():
            user = serializer.save()
            error = _link_handler(request.user, user, int(values['handler']) if values['handler'].isdigit() else None)
            if error:
                raise ValueError(error)
            audit.record(request.user, 'created', user, {'role': values['role']}, target_type='user')
    except ValueError as exc:
        values['password'] = ''
        return _render_drawer(request, 'users/_new.html', {**context, 'values': values,
                                                            'errors': {'handler': str(exc)}}, status=422)
    except Exception as exc:  # serializer raises DRF ValidationError on races
        fields, general = _flatten(getattr(exc, 'detail', {}) or {'error': ['The user could not be created.']})
        return _render_drawer(request, 'users/_new.html', {**context, 'values': values, 'errors': fields,
                                                            'general_errors': general}, status=422)
    message = f'{_display(user)} was created as {user.username}.'
    if generated:
        ok, mail_message = issue_temporary_password(user, request.user)
        message += ' ' + (mail_message if ok else 'The welcome email could not be sent: use "Reset password".')
    else:
        message += ' They must change the temporary password at first sign-in.'
    response = _render_drawer(request, 'users/_drawer.html', {**_drawer_context(request, user), 'just_saved': True})
    return _trigger(_toast(response, message), **{'users:refresh': True})


def _render_drawer(request, template, context, status=200):
    if _is_htmx(request) and request.headers.get('HX-Boosted') != 'true':
        return render(request, template, context, status=status)
    context['page_template'] = template
    return render(request, 'users/detail_page.html', context, status=status)


def _action_response(request, user, message, ok=True):
    if not _is_htmx(request):
        from django.contrib import messages
        (messages.success if ok else messages.error)(request, message)
        return redirect('user_management_page')
    if not ok:
        response = HttpResponse(status=204)  # keep the drawer as it is; just show the error toast
    elif user is not None and _visible_users().filter(pk=user.pk).exists():
        response = render(request, 'users/_drawer.html', _drawer_context(request, User.objects.get(pk=user.pk)))
    else:
        response = _trigger(HttpResponse(status=200), closeDrawer=True)
    return _trigger(_toast(response, message, 'success' if ok else 'error'), **{'users:refresh': True})


@_login_required
@require_action(Action.MANAGE_USERS)
@require_POST
def user_reset_password(request, user_id):
    user = _visible_users().filter(pk=user_id).first()
    if user is None:
        raise Http404('User not found')
    if user.pk == request.user.pk:
        return _action_response(request, user, 'Use "Change password" to change your own password.', ok=False)
    ok, message = issue_temporary_password(user, request.user)
    return _action_response(request, user, message, ok)


@_login_required
@require_action(Action.MANAGE_USERS)
@require_POST
def user_set_active(request, user_id):
    user = _visible_users().filter(pk=user_id).first()
    if user is None:
        raise Http404('User not found')
    active = request.POST.get('active') == '1'
    if not active:
        error = _guard_self_and_last_admin(request.user, user, 'deactivate')
        if error:
            return _action_response(request, user, error, ok=False)
    _set_active(request.user, user, active)
    verb = 'reactivated' if active else 'deactivated'
    return _action_response(request, user, f'{_display(user)} was {verb}.')


@_login_required
@require_action(Action.MANAGE_USERS)
@require_POST
def user_delete(request, user_id):
    user = _visible_users().filter(pk=user_id).first()
    if user is None:
        raise Http404('User not found')
    confirm = (request.POST.get('confirm') or request.POST.get('reason') or '').strip()
    if confirm and confirm != user.username:
        return _action_response(request, user, 'The username you typed does not match.', ok=False)
    error = _guard_self_and_last_admin(request.user, user, 'delete')
    if error:
        return _action_response(request, user, error, ok=False)
    _soft_delete(request.user, user)
    return _action_response(request, None, f'{_display(user)} was deleted. Their history is kept.')


@_login_required
@require_action(Action.MANAGE_USERS)
@require_GET
def admin_directory_page(request):
    visible = _visible_users()
    return render(request, 'admin_directory_page.html', {
        'user_count': visible.filter(is_active=True).count(),
        'pending_password': visible.filter(is_active=True, more_user_details__must_change_password=True).count(),
        'recent_activity': AuditLog.objects.select_related('actor')[:8],
    })


# ============================================================================
# JSON APIs (kept for compatibility)
# ============================================================================
_ADMIN_API = [IsAuthenticated, Allows.to(Action.MANAGE_USERS)]


@api_view(['GET'])
@permission_classes(_ADMIN_API)
def fetch_all_users(request):
    users = _visible_users().select_related('more_user_details', 'more_user_details__branch').order_by(
        'first_name', 'last_name', 'id')
    data = []
    for user in users:
        d = _details(user)
        data.append({
            'user_id': user.pk,
            'name': _display(user),
            'pf': d.pf if d else None,
            'username': user.username,
            'email': user.email,
            'role': d.role if d else None,
            'status': user_status(user)[0],
            'branch': d.branch.name if d and d.branch_id else None,
            'date_joined': timezone.localtime(user.date_joined).strftime('%d/%m/%Y') if user.date_joined else '',
            'last_login': 'Never Logged in' if user.last_login is None
            else timezone.localtime(user.last_login).strftime('%d/%m/%Y - %I:%M %p'),
        })
    visible = _visible_users()
    admins = visible.filter(more_user_details__role=Role.ADMIN).count()
    sub_admins = visible.filter(more_user_details__role=Role.SUB_ADMIN).count()
    viewers = visible.filter(more_user_details__role=Role.VIEWER).count()
    return JsonResponse({'data': data, 'count_info': {'admins_count': admins, 'sub_admins_count': sub_admins,
                                                      'viewers_count': viewers,
                                                      'total_users': admins + sub_admins + viewers}})


@api_view(['POST'])
@permission_classes(_ADMIN_API)
def create_user(request):
    serializer = serializers.UserDetailsSerializer(data=request.data, context={'created_by': request.user})
    serializer.is_valid(raise_exception=True)
    user = serializer.save()
    audit.record(request.user, 'created', user, {'role': _role(user)}, target_type='user')
    return JsonResponse({'message': f'Successfully made {user.first_name} {user.last_name} as {user.username}'},
                        status=201)


@api_view(['PATCH'])
@permission_classes(_ADMIN_API)
def update_user(request, user_id):
    user = _visible_users().filter(pk=user_id).first()
    if user is None:
        return Response({'error': 'User not found.'}, status=status.HTTP_404_NOT_FOUND)
    old_role = _role(user)
    serializer = serializers.UserDetailsSerializer(user, data=request.data, partial=True)
    serializer.is_valid(raise_exception=True)
    user = serializer.save()
    audit.record(request.user, 'updated', user, target_type='user')
    if old_role != _role(user):
        audit.record(request.user, 'role_changed', user, {'from': old_role, 'to': _role(user)}, target_type='user')
    return JsonResponse({'message': f'Successfully updated {user.first_name} {user.last_name}'}, status=200)


@api_view(['DELETE'])
@permission_classes(_ADMIN_API)
def delete_user(request, user_id, pf=None):
    """Soft delete (the account is disabled and hidden; history is kept)."""
    user = _visible_users().filter(pk=user_id).first()
    if user is None:
        return Response({'error': 'User not found.'}, status=status.HTTP_404_NOT_FOUND)
    error = _guard_self_and_last_admin(request.user, user, 'delete')
    if error:
        return Response({'error': error}, status=status.HTTP_400_BAD_REQUEST)
    _soft_delete(request.user, user)
    return JsonResponse({'success': f'Successfully deleted {_display(user)}'}, status=200)
