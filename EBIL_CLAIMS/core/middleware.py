import logging
import re
import time
import uuid

from django.conf import settings
from django.contrib.auth import logout
from django.core.cache import cache
from django.db import connection
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import urlencode

from .permissions import is_admin, wants_json
from .request_context import request_id_var, user_id_var

logger = logging.getLogger('core.requests')

_REQUEST_ID_RE = re.compile(r'^[A-Za-z0-9._-]{8,64}$')


def is_htmx(request):
    return request.headers.get('HX-Request') == 'true'


def client_redirect(request, url, json_message=None, status=401):
    """Redirect that also works for htmx and fetch() callers."""
    if is_htmx(request):
        response = HttpResponse(status=204)
        response['HX-Redirect'] = url
        return response
    if wants_json(request):
        return JsonResponse({'error': json_message or 'Please sign in again.', 'redirect': url}, status=status)
    return redirect(url)


class HealthCheckMiddleware:
    """/healthz and /readyz answer before host validation and HTTPS redirects,
    so Docker and load balancers can probe the container directly."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path == '/healthz':
            return HttpResponse('ok', content_type='text/plain')
        if request.path == '/readyz':
            checks = {}
            try:
                with connection.cursor() as cursor:
                    cursor.execute('SELECT 1')
                checks['database'] = 'ok'
            except Exception:
                logger.exception('Readiness check: database unreachable')
                checks['database'] = 'error'
            try:
                cache.set('readyz', '1', 5)
                checks['cache'] = 'ok' if cache.get('readyz') == '1' else 'error'
            except Exception:
                logger.exception('Readiness check: cache unreachable')
                checks['cache'] = 'error'
            ok = all(v == 'ok' for v in checks.values())
            return JsonResponse({'status': 'ok' if ok else 'error', 'checks': checks}, status=200 if ok else 503)
        return self.get_response(request)


class RequestIDMiddleware:
    """Gives every request an ID: logged on every line, returned in X-Request-ID,
    and shown on error pages so support can find the exact failure."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.headers.get('X-Request-ID', '')
        request_id = incoming if _REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex
        request.request_id = request_id
        token = request_id_var.set(request_id)
        user_token = user_id_var.set(None)
        started = time.perf_counter()
        try:
            response = self.get_response(request)
        finally:
            request_id_var.reset(token)
            user_id_var.reset(user_token)
        elapsed_ms = round((time.perf_counter() - started) * 1000)
        response['X-Request-ID'] = request_id
        if elapsed_ms >= getattr(settings, 'SLOW_REQUEST_MS', 1000):
            logger.warning('Slow request %s %s took %sms', request.method, request.path, elapsed_ms,
                           extra={'duration_ms': elapsed_ms, 'status': response.status_code})
        return response


class UserContextMiddleware:
    """Puts the user ID (never personal data) on logs and Sentry events."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if user is not None and user.is_authenticated:
            user_id_var.set(user.pk)
            try:
                import sentry_sdk
                sentry_sdk.set_user({'id': user.pk})
            except ImportError:  # pragma: no cover
                pass
        return self.get_response(request)


class IdleTimeoutMiddleware:
    """Signs a user out after IDLE_TIMEOUT_SECONDS without any request."""

    TOUCH_EVERY = 30  # seconds; avoids writing the session on every request

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        timeout = getattr(settings, 'IDLE_TIMEOUT_SECONDS', 1800)
        if user is not None and user.is_authenticated and timeout:
            now = int(time.time())
            last = request.session.get('last_activity')
            if isinstance(last, int) and now - last > timeout:
                logout(request)
                login_url = reverse('login_page') + '?' + urlencode({'next': request.get_full_path(),
                                                                     'reason': 'idle'})
                return client_redirect(request, login_url, 'You were signed out after 30 minutes of inactivity.')
            if not isinstance(last, int) or now - last >= self.TOUCH_EVERY:
                request.session['last_activity'] = now
        response = self.get_response(request)
        if user is not None and user.is_authenticated and timeout:
            response['X-Idle-Timeout'] = str(timeout)
        return response


class AdminTwoFactorMiddleware:
    """Administrators must confirm a TOTP code (django-otp) every session."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if (getattr(settings, 'REQUIRE_ADMIN_2FA', False) and user is not None and user.is_authenticated
                and (is_admin(user) or user.is_staff) and not user.is_verified()):
            allowed = {
                reverse('two_factor_setup'), reverse('two_factor_verify'), reverse('logout'),
                reverse('login_page'), reverse('first_time_password_change'), reverse('password_change_done'),
                reverse('session_keepalive'), reverse('client_error_report'),
            }
            path = request.path
            if path not in allowed and not path.startswith(settings.STATIC_URL):
                from django_otp import devices_for_user
                has_device = any(True for _ in devices_for_user(user, confirmed=True))
                target = reverse('two_factor_verify' if has_device else 'two_factor_setup')
                if request.method == 'GET' and not is_htmx(request) and not wants_json(request):
                    target += '?' + urlencode({'next': request.get_full_path()})
                return client_redirect(request, target, 'Two-factor verification is required.', status=403)
        return self.get_response(request)
