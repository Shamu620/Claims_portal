import json
import logging
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, password_validation, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.tasks import TaskResultStatus
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from rest_framework.permissions import BasePermission

from core.permissions import Action, role_of
from core.permissions import can as _can
from user_accounts import ratelimit, tasks
from user_accounts.models import MoreUserDetails, Otp

logger = logging.getLogger(__name__)

TEMPORARY_PASSWORD_LIFETIME = timedelta(hours=24)

# Rate limits
LOGIN_FAILURES_PER_USER = 5          # per 15 minutes
LOGIN_FAILURES_PER_IP = 20           # per 15 minutes
LOGIN_WINDOW = 15 * 60
OTP_SENDS_PER_EMAIL = 3              # per 15 minutes
OTP_SENDS_PER_IP = 10                # per hour
OTP_CONFIRMS_PER_IP = 20             # per hour

GENERIC_OTP_SENT = "If an account exists for that email, a verification code has been sent."
GENERIC_OTP_INVALID = ("The verification code is invalid or has expired. "
                       "Please request a new code or contact the claims portal support.")


# ==========ROLE-BASED-AUTHENTICATION===================
# One source of truth: core.permissions (Admin / Sub-Admin / Viewer).
def get_role(user):
    return role_of(user)


def is_admin(user: Any):
    """For Django views (user_passes_test)."""
    return bool(getattr(user, 'is_authenticated', False) and _can(user, Action.MANAGE_USERS))


class IsAdminRole(BasePermission):
    """For DRF views."""

    def has_permission(self, request, view):
        return _can(request.user, Action.MANAGE_USERS)


def _initials(user):
    first = user.first_name.strip()[0].upper() if user.first_name and user.first_name.strip() else ""
    last = user.last_name.strip()[0].upper() if user.last_name and user.last_name.strip() else ""
    return f"{first}{last}" or "-"


def _user_context(user):
    return {
        "name_initials": _initials(user),
        "username": user.username,
        "first_name": user.first_name,
    }


def _json_body(request):
    try:
        data = json.loads(request.body or b'{}')
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _single_user_by_email(email):
    """Return the only active user with this email, or None (never raises)."""
    users = list(User.objects.filter(email__iexact=email, is_active=True)[:2])
    return users[0] if len(users) == 1 else None


# ==================PASSWORD RECOVERY=========================
@never_cache
@ensure_csrf_cookie
@require_http_methods(['GET', 'POST'])
def recover_password_send_otp(request):
    if request.method != 'POST':
        return render(request, 'forgot_password_page.html')

    email_input = str(_json_body(request).get('email') or '').strip()
    try:
        validate_email(email_input)
    except DjangoValidationError:
        return JsonResponse({"error": "Please enter a valid email address."}, status=400)

    ip = ratelimit.client_ip(request)
    email_key = email_input.lower()
    if (ratelimit.is_limited('otp-send-email', email_key, OTP_SENDS_PER_EMAIL)
            or ratelimit.is_limited('otp-send-ip', ip, OTP_SENDS_PER_IP)):
        return JsonResponse({"error": "Too many requests. Please wait a few minutes and try again."}, status=429)
    ratelimit.hit('otp-send-email', email_key, 15 * 60)
    ratelimit.hit('otp-send-ip', ip, 60 * 60)

    user = _single_user_by_email(email_input)
    if user is not None:
        # The code is generated and emailed inside the background task (never in its arguments).
        try:
            tasks.send_otp_email.enqueue(user.pk)
        except Exception:
            logger.exception("Could not queue the OTP email")
    else:
        logger.info("Password recovery requested for an unknown or ambiguous email")

    # Same response whether or not the email exists (no account enumeration).
    return JsonResponse({"success": GENERIC_OTP_SENT}, status=200)


@never_cache
@require_POST
def recover_password_confirm_otp(request):
    data = _json_body(request)
    otp_input = str(data.get('verification_code') or '').strip()
    email = str(data.get('email') or '').strip()
    if not otp_input or not email:
        return JsonResponse({"error": "Please enter the email and the verification code."}, status=400)

    ip = ratelimit.client_ip(request)
    if ratelimit.is_limited('otp-confirm-ip', ip, OTP_CONFIRMS_PER_IP):
        return JsonResponse({"error": "Too many attempts. Please wait and try again later."}, status=429)
    ratelimit.hit('otp-confirm-ip', ip, 60 * 60)

    otp = Otp.objects.filter(email__iexact=email).order_by('-creation_time').first()
    if otp is None or otp.clear_if_expired():
        return JsonResponse({"error": GENERIC_OTP_INVALID}, status=400)
    if otp.is_locked():
        otp.delete()
        return JsonResponse({"error": "Too many wrong codes. Please request a new code."}, status=429)
    if not otp.check_code(otp_input):
        Otp.objects.filter(pk=otp.pk).update(attempts=otp.attempts + 1)
        return JsonResponse({"error": GENERIC_OTP_INVALID}, status=400)

    user = _single_user_by_email(email)
    if user is None:
        otp.delete()
        return JsonResponse({"error": GENERIC_OTP_INVALID}, status=400)

    # The task generates the password, emails it, and only then sets it, so a mail
    # failure can never leave the user locked out with an unknown password.
    failed = JsonResponse({"error": "We could not send the email right now. Please try again later."}, status=503)
    try:
        result = tasks.send_temporary_password.enqueue(user.pk, 'forgot')
    except Exception:
        logger.exception("Could not queue the temporary password email")
        return failed
    if result.is_finished:
        if not (result.status == TaskResultStatus.SUCCESSFUL and result.return_value):
            return failed
    else:
        Otp.objects.filter(email__iexact=user.email).delete()  # single use, even while the email is queued
    return JsonResponse({"success": "A temporary password has been sent to your email."}, status=200)


# ==================USER MANAGEMENT=========================
@require_POST
@login_required(login_url='login_page')
def get_user_name_initials(request):
    return JsonResponse({
        "name_initials": _initials(request.user),
        "role": get_role(request.user) or "User",
    }, status=200)


# User management pages and APIs live in user_accounts/management_views.py.


# ==================AUTHENTICATION=========================
@require_POST  # prevents CSRF logout via simple links
@login_required(login_url='login_page')
def logout_view(request):
    logout(request)
    return redirect('login_page')


def _safe_next(request):
    next_url = request.POST.get('next') or request.GET.get('next')
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()},
                                                     require_https=request.is_secure()):
        return next_url
    return None


@never_cache  # never serve a cached login page (its CSRF token would be stale)
@ensure_csrf_cookie
@require_http_methods(['GET', 'POST'])
def login_page(request):
    if request.method == "POST":
        user_input = request.POST.get('user_input', '').strip()
        password_input = request.POST.get('password', '')
        ip = ratelimit.client_ip(request)
        user_key = user_input.lower()

        if (ratelimit.is_limited('login-user', user_key, LOGIN_FAILURES_PER_USER)
                or ratelimit.is_limited('login-ip', ip, LOGIN_FAILURES_PER_IP)):
            messages.error(request, "Too many failed sign-in attempts. Please wait 15 minutes and try again.")
            return redirect(request.get_full_path())

        # Resolve an email to its username (only when it identifies exactly one user)
        resolved_username = user_input
        if '@' in user_input:
            user_obj = _single_user_by_email(user_input)
            if user_obj is not None:
                resolved_username = user_obj.username

        user = authenticate(request, username=resolved_username, password=password_input)
        if user is None:
            ratelimit.hit('login-user', user_key, LOGIN_WINDOW)
            ratelimit.hit('login-ip', ip, LOGIN_WINDOW)
            request.session['last_login_input'] = user_input[:150]
            messages.error(request, "Invalid username or password.")
            # Post/Redirect/Get: refreshing the page never re-sends the password.
            return redirect(request.get_full_path())

        ratelimit.reset('login-user', user_key)
        login(request, user)
        # "Remember me": keep the session for SESSION_COOKIE_AGE; otherwise it ends when the
        # browser closes. The 30-minute idle timeout applies either way.
        request.session.set_expiry(settings.SESSION_COOKIE_AGE if request.POST.get('remember_me') else 0)

        details = getattr(user, 'more_user_details', None) if hasattr(user, 'more_user_details') else None
        if details is not None and details.must_change_password:
            return redirect('first_time_password_change')

        next_url = _safe_next(request)
        if next_url:
            return redirect(next_url)
        return redirect('dashboard')

    if request.user.is_authenticated and request.GET.get('next') is None:
        return redirect('dashboard')
    return render(request, 'login_page.html', {
        "next": _safe_next(request) or "",
        "idle": request.GET.get('reason') == 'idle',
        "last_user_input": request.session.pop('last_login_input', ''),
    })


def _validate_new_password(request, user, old_password, new_password, confirm_password):
    """Return a list of error messages (empty if the new password is acceptable)."""
    if not new_password:
        return ["Please enter a new password."]
    if new_password != confirm_password:
        return ["The new password and its confirmation do not match."]
    if old_password and new_password == old_password:
        return ["The new password must be different from the current one."]
    try:
        password_validation.validate_password(new_password, user=user)
    except DjangoValidationError as exc:
        return list(exc.messages)
    return []


def _apply_new_password(request, user, new_password):
    with transaction.atomic():
        user.set_password(new_password)
        user.save(update_fields=['password'])
        MoreUserDetails.objects.filter(details=user).update(
            must_change_password=False, temporary_password_expires_at=None)
    # Keep the user logged in with the updated session hash
    update_session_auth_hash(request, user)


@never_cache
@require_http_methods(['GET', 'POST'])
@login_required(login_url='login_page')
def first_time_password_change(request):
    user = request.user
    details = getattr(user, 'more_user_details', None) if hasattr(user, 'more_user_details') else None
    if details is None or not details.must_change_password:
        # Not a first-time user: use the normal change-password page instead.
        return redirect('change_password')

    if request.method == "POST":
        old_password = request.POST.get('old_password', '')
        new_password = request.POST.get('new_password', '')
        confirm_password = request.POST.get('confirm_password', '')

        if not user.check_password(old_password):
            messages.error(request, "The temporary password you entered is incorrect.")
            return redirect('first_time_password_change')
        errors = _validate_new_password(request, user, old_password, new_password, confirm_password)
        if errors:
            for error in errors:
                messages.error(request, error)
            return redirect('first_time_password_change')

        _apply_new_password(request, user, new_password)
        return redirect('password_change_done')

    return render(request, 'first_time_password_change.html', _user_context(user))


@never_cache
@require_http_methods(['GET', 'POST'])
@login_required(login_url='login_page')
def change_password(request):
    user = request.user
    if request.method == "POST":
        old_password = request.POST.get('old_password', '')
        new_password = request.POST.get('new_password', '')
        confirm_password = request.POST.get('confirm_password', '')

        if ratelimit.is_limited('change-password', user.pk, LOGIN_FAILURES_PER_USER):
            messages.error(request, "Too many wrong attempts. Please wait 15 minutes and try again.")
            return redirect('change_password')
        if not user.check_password(old_password):
            ratelimit.hit('change-password', user.pk, LOGIN_WINDOW)
            return redirect('change_password_incorrect')
        errors = _validate_new_password(request, user, old_password, new_password, confirm_password)
        if errors:
            for error in errors:
                messages.error(request, error)
            return redirect('change_password')

        ratelimit.reset('change-password', user.pk)
        _apply_new_password(request, user, new_password)
        return redirect('password_change_done')

    return render(request, "change_password.html", _user_context(user))


@require_GET
@login_required(login_url='login_page')
def password_change_done(request):
    return render(request, 'successful_password_change.html', _user_context(request.user))


@require_GET
@login_required(login_url='login_page')
def change_password_incorrect(request):
    return render(request, 'incorrect_current_password.html', _user_context(request.user))


@require_GET
def admin_contacts_page(request):
    # Intentionally public: it is linked from the login page ("Don't have an account?").
    return render(request, 'admin_contacts_page.html')
