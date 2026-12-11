import json
import logging
import secrets

import segno
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from django_otp import devices_for_user
from django_otp import login as otp_login
from django_otp.plugins.otp_static.models import StaticDevice, StaticToken
from django_otp.plugins.otp_totp.models import TOTPDevice

from user_accounts import ratelimit

from . import audit
from .models import Notification, SavedView, UserPreference
from .permissions import is_admin

logger = logging.getLogger('core')
client_logger = logging.getLogger('client')


def _login_required(view):
    return login_required(view, login_url='login_page')


def _safe_next(request, default='dashboard'):
    candidate = request.POST.get('next') or request.GET.get('next')
    if candidate and url_has_allowed_host_and_scheme(candidate, allowed_hosts={request.get_host()},
                                                     require_https=request.is_secure()):
        return candidate
    return reverse(default)


def _json_body(request):
    try:
        data = json.loads(request.body or b'{}')
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


# ============================================================================
# Session / preferences
# ============================================================================
@_login_required
@require_POST
def session_keepalive(request):
    """'Stay signed in' button. The idle middleware already refreshed the clock."""
    return JsonResponse({'ok': True, 'idle_timeout': settings.IDLE_TIMEOUT_SECONDS})


@_login_required
@require_POST
def preferences(request):
    data = _json_body(request)
    if data is None:
        data = request.POST.dict()
    pref, _ = UserPreference.objects.get_or_create(user=request.user)
    changed = {}
    for key, value in data.items():
        if key == 'columns' and isinstance(value, dict):
            from claim_handling.queries import COLUMNS, LISTS
            columns = dict(pref.data.get('columns') or {})
            for slug, cols in value.items():
                if slug in LISTS and isinstance(cols, list):
                    columns[slug] = [c for c in cols if c in COLUMNS][:30]
            changed['columns'] = columns
        elif key == 'page_size':
            try:
                value = int(value)
            except (TypeError, ValueError):
                continue
            if value in UserPreference.ALLOWED_KEYS['page_size']:
                changed[key] = value
        elif key == 'digest':
            changed[key] = value in (True, 'true', 'on', '1', 1)
        elif key in UserPreference.ALLOWED_KEYS and value in UserPreference.ALLOWED_KEYS[key]:
            changed[key] = value
    if changed:
        pref.data = {**pref.data, **changed}
        pref.save(update_fields=['data', 'updated_at'])
    if request.headers.get('HX-Request') == 'true' or 'application/json' not in request.headers.get('Accept', ''):
        if request.content_type != 'application/json':
            messages.success(request, 'Preferences saved.')
            return redirect('profile')
    return JsonResponse({'ok': True, 'saved': sorted(changed)})


@_login_required
@require_GET
def profile(request):
    user = request.user
    devices = list(devices_for_user(user, confirmed=True)) if is_admin(user) or user.is_staff else []
    handler = getattr(user, 'handler_profile', None) if hasattr(user, 'handler_profile') else None
    details = getattr(user, 'more_user_details', None) if hasattr(user, 'more_user_details') else None
    return render(request, 'core/profile.html', {
        'pref': UserPreference.for_user(user),
        'two_factor_enabled': any(isinstance(d, TOTPDevice) for d in devices),
        'requires_2fa': settings.REQUIRE_ADMIN_2FA and (is_admin(user) or user.is_staff),
        'handler': handler,
        'details': details,
        'page_sizes': sorted(UserPreference.ALLOWED_KEYS['page_size']),
        'saved_views_list': list(user.saved_views.all()),
    })


# ============================================================================
# Saved views
# ============================================================================
@_login_required
@require_POST
def saved_view_create(request):
    name = ' '.join((request.POST.get('name') or '').split())[:60]
    path = request.POST.get('path') or ''
    query = (request.POST.get('query') or '')[:1000]
    if not name or not path.startswith('/Home/claims/'):
        return _hx_toast('Give the view a name.', 'error', status=422)
    if request.user.saved_views.count() >= 20:
        return _hx_toast('You can keep up to 20 saved views. Delete one first.', 'error', status=422)
    SavedView.objects.update_or_create(user=request.user, name=name, defaults={'path': path, 'query': query})
    response = _hx_toast(f'Saved view "{name}" added to the sidebar.')
    response['HX-Refresh'] = 'false'
    return response


@_login_required
@require_POST
def saved_view_delete(request, pk):
    view = get_object_or_404(SavedView, pk=pk, user=request.user)
    view.delete()
    if request.headers.get('HX-Request') == 'true':
        return _hx_toast(f'Saved view "{view.name}" deleted.')
    return redirect('profile')


def _hx_toast(message, kind='success', status=200):
    response = HttpResponse(status=status if status != 200 else 204)
    response['HX-Trigger'] = json.dumps({'toast': {'type': kind, 'message': message}})
    return response


# ============================================================================
# Notifications
# ============================================================================
@_login_required
@require_GET
def notifications(request):
    items = list(Notification.objects.filter(user=request.user)[:15])
    unread = sum(1 for n in items if n.read_at is None)
    return render(request, 'core/_notifications.html', {'items': items, 'unread': unread})


@_login_required
@require_POST
def notifications_read(request):
    Notification.objects.filter(user=request.user, read_at__isnull=True).update(read_at=timezone.now())
    if request.headers.get('HX-Request') == 'true':
        return notifications(_as_get(request))
    return redirect('dashboard')


def _as_get(request):
    request.method = 'GET'
    return request


@_login_required
@require_GET
def notification_open(request, pk):
    note = get_object_or_404(Notification, pk=pk, user=request.user)
    if note.read_at is None:
        note.read_at = timezone.now()
        note.save(update_fields=['read_at'])
    target = note.url if note.url.startswith('/') and not note.url.startswith('//') else reverse('dashboard')
    return redirect(target)


# ============================================================================
# Front-end error reports (sent with navigator.sendBeacon)
# ============================================================================
@csrf_exempt  # sendBeacon cannot send headers; protected by session + same-origin check below
@require_POST
def client_error_report(request):
    origin = request.headers.get('Origin')
    if origin and origin.split('://', 1)[-1] != request.get_host():
        return HttpResponse(status=403)
    if not request.user.is_authenticated:
        return HttpResponse(status=204)
    if ratelimit.is_limited('client-errors', request.user.pk, 30):
        return HttpResponse(status=204)
    ratelimit.hit('client-errors', request.user.pk, 3600)
    data = _json_body(request) or {}
    client_logger.error('Browser error: %s', str(data.get('message', ''))[:500], extra={
        'source': str(data.get('source', ''))[:300],
        'line': data.get('line') if isinstance(data.get('line'), int) else 0,
        'page': str(data.get('page', ''))[:200], 'stack': str(data.get('stack', ''))[:2000],
    })
    return HttpResponse(status=204)


# ============================================================================
# Two-factor login for administrators (TOTP, django-otp)
# ============================================================================
BACKUP_CODE_COUNT = 10


def _qr_data_uri(device):
    return segno.make(device.config_url, error='m').svg_data_uri(scale=5, border=2)


@never_cache
@_login_required
@require_http_methods(['GET', 'POST'])
def two_factor_setup(request):
    user = request.user
    if any(True for _ in devices_for_user(user, confirmed=True)):
        if request.user.is_verified():
            messages.info(request, 'Two-factor login is already set up.')
            return redirect(_safe_next(request))
        return redirect(f"{reverse('two_factor_verify')}?next={_safe_next(request)}")

    device = TOTPDevice.objects.filter(user=user, confirmed=False).first()
    if device is None:
        device = TOTPDevice.objects.create(user=user, name='Authenticator app', confirmed=False)
    errors = []
    if request.method == 'POST':
        if ratelimit.is_limited('2fa-setup', user.pk, 10):
            errors.append('Too many attempts. Please wait 15 minutes and try again.')
        else:
            token = ''.join((request.POST.get('token') or '').split())
            if token.isdigit() and device.verify_token(token):
                device.confirmed = True
                device.save()
                otp_login(request, device)
                static, _ = StaticDevice.objects.get_or_create(user=user, name='Backup codes',
                                                               defaults={'confirmed': True})
                static.token_set.all().delete()
                codes = [f'{secrets.randbelow(10**8):08d}' for _ in range(BACKUP_CODE_COUNT)]
                for code in codes:
                    StaticToken.objects.create(device=static, token=code)
                audit.record(user, '2fa_enabled', user, target_type='user')
                return render(request, 'core/two_factor_backup_codes.html',
                              {'codes': codes, 'next': _safe_next(request)})
            ratelimit.hit('2fa-setup', user.pk, 15 * 60)
            errors.append('That code is not valid. Check the time on your phone and try the newest code.')
    return render(request, 'core/two_factor_setup.html', {
        'qr_data_uri': _qr_data_uri(device),
        'secret': _base32(device.bin_key),
        'errors': errors,
        'next': _safe_next(request),
    })


def _base32(raw):
    import base64
    key = base64.b32encode(raw).decode().rstrip('=')
    return ' '.join(key[i:i + 4] for i in range(0, len(key), 4))


@never_cache
@_login_required
@require_http_methods(['GET', 'POST'])
def two_factor_verify(request):
    user = request.user
    if user.is_verified():
        return redirect(_safe_next(request))
    devices = list(devices_for_user(user, confirmed=True))
    if not devices:
        return redirect(f"{reverse('two_factor_setup')}?next={_safe_next(request)}")
    errors = []
    if request.method == 'POST':
        if ratelimit.is_limited('2fa-verify', user.pk, 10):
            errors.append('Too many attempts. Please wait 15 minutes and try again.')
        else:
            token = ''.join((request.POST.get('token') or '').split())
            for device in devices:
                if token and device.verify_token(token):
                    otp_login(request, device)
                    ratelimit.reset('2fa-verify', user.pk)
                    if isinstance(device, StaticDevice):
                        left = device.token_set.count()
                        messages.warning(request, f'You used a backup code. {left} backup code(s) left.')
                    return redirect(_safe_next(request))
            ratelimit.hit('2fa-verify', user.pk, 15 * 60)
            errors.append('That code is not valid. Try the newest code from your authenticator app, '
                          'or one of your backup codes.')
    return render(request, 'core/two_factor_verify.html', {'errors': errors, 'next': _safe_next(request)})


# ============================================================================
# Error pages (with the request ID for support)
# ============================================================================
def server_error(request):
    from django.template import loader
    try:
        body = loader.get_template('500.html').render({'request_id': getattr(request, 'request_id', '')})
    except Exception:  # never fail while reporting a failure
        body = '<h1>Server error</h1>'
    return HttpResponse(body, status=500)
