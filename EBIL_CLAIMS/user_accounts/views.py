import json
import logging
import secrets
import string
import threading
from datetime import timedelta
from typing import Any

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout, password_validation, update_session_auth_hash
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.models import User
from django.core.exceptions import ObjectDoesNotExist, ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_http_methods, require_POST
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response

from user_accounts import ratelimit, serializers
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
def get_role(user):
    try:
        return user.more_user_details.role
    except (ObjectDoesNotExist, AttributeError):
        return None


def is_admin(user: Any):
    """For Django views (user_passes_test)."""
    return bool(getattr(user, 'is_authenticated', False) and get_role(user) == 'Admin')


class IsAdminRole(BasePermission):
    """For DRF views."""

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and get_role(request.user) == 'Admin')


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


def _send_mail_async(**kwargs):
    """Send an email in a background thread so SMTP never blocks the request."""
    def run():
        try:
            send_mail(fail_silently=False, **kwargs)
        except Exception:
            logger.exception("Failed to send email to %s", kwargs.get('recipient_list'))
    threading.Thread(target=run, daemon=True).start()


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


def _generate_temporary_password(user):
    alphabet = string.ascii_letters + string.digits + "!#$%&*+-=?@^_"
    for _ in range(20):
        candidate = ''.join(secrets.choice(alphabet) for _ in range(12))
        try:
            password_validation.validate_password(candidate, user=user)
            return candidate
        except DjangoValidationError:
            continue
    return secrets.token_urlsafe(12)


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
        code = f"{secrets.randbelow(1_000_000):06d}"  # cryptographically secure
        with transaction.atomic():
            Otp.objects.filter(email__iexact=user.email).delete()
            otp = Otp(email=user.email)
            otp.set_code(code)
            otp.save()
        _send_mail_async(
            subject="Claims Portal Password Recovery",
            message=(
                f"Hello {user.first_name},\n\n"
                f"Your one-time password (OTP) is {code}.\n"
                "This code will expire in 10 minutes. Please do not share this code with anyone.\n"
                "If you did not request this, please ignore this email.\n\n"
                "Best regards,\nClaims Portal Support"
            ),
            from_email=None,
            recipient_list=[user.email],
        )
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

    temporary_password = _generate_temporary_password(user)
    # Send synchronously (with EMAIL_TIMEOUT) BEFORE changing the password, so a
    # mail failure never leaves the user locked out with an unknown password.
    try:
        send_mail(
            subject="Your Temporary Claims Portal Password",
            message=(
                f"Hello {user.first_name},\n\n"
                "We received a request to reset the password for your Claims portal account.\n"
                f"Your temporary password is: {temporary_password}\n"
                "For security purposes, this password is valid for the next 24 hours only.\n"
                "Log in with your email address and this temporary password; you will then be asked "
                "to set a new password.\n"
                "If you did not request this password reset, contact our support team immediately.\n\n"
                "Best regards,\nClaims Portal Support"
            ),
            from_email=None,
            recipient_list=[user.email],
            fail_silently=False,
        )
    except Exception:
        logger.exception("Failed to send the temporary password email")
        return JsonResponse({"error": "We could not send the email right now. Please try again later."},
                            status=503)

    with transaction.atomic():
        user.set_password(temporary_password)
        user.save(update_fields=['password'])
        # Force a change at next login; the temporary password expires after 24 hours.
        # (Accounts without portal details, e.g. command-line superusers, have no flag to set.)
        MoreUserDetails.objects.filter(details=user).update(
            must_change_password=True,
            temporary_password_expires_at=timezone.now() + TEMPORARY_PASSWORD_LIFETIME,
        )
        Otp.objects.filter(email__iexact=user.email).delete()

    return JsonResponse({"success": "A temporary password has been sent to your email."}, status=200)


# ==================USER MANAGEMENT=========================
@require_POST
@login_required(login_url='login_page')
def get_user_name_initials(request):
    return JsonResponse({
        "name_initials": _initials(request.user),
        "role": get_role(request.user) or "User",
    }, status=200)


@require_GET
@login_required(login_url='login_page')
@user_passes_test(is_admin)
def user_management_page(request):
    return render(request, 'user_management.html', {
        "role": get_role(request.user) or "User",
        "name_initials": _initials(request.user),
    })


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsAdminRole])
def fetch_all_users(request):
    users_data = User.objects.values(
        'id', 'first_name', 'last_name', 'email', 'more_user_details__pf', 'username',
        'more_user_details__role', 'date_joined', 'last_login'
    ).order_by('first_name', 'last_name', 'id')

    data = []
    for user in users_data:
        data.append({
            "user_id": user['id'],
            "name": f"{user['first_name'] or ''} {user['last_name'] or ''}".strip(),
            "pf": user['more_user_details__pf'],
            "username": user['username'],
            "email": user['email'],
            "role": user['more_user_details__role'],
            "date_joined": timezone.localtime(user['date_joined']).strftime('%d/%m/%Y') if user['date_joined'] else "",
            "last_login": "Never Logged in" if user['last_login'] is None
            else timezone.localtime(user['last_login']).strftime("%d/%m/%Y - %I:%M %p"),
        })

    admins = MoreUserDetails.objects.filter(role='Admin').count()
    sub_admins = MoreUserDetails.objects.filter(role='Sub-Admin').count()
    return JsonResponse({
        "data": data,
        "count_info": {
            "admins_count": admins,
            "sub_admins_count": sub_admins,
            "total_users": admins + sub_admins,
        },
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated, IsAdminRole])
def create_user(request):
    serializer = serializers.UserDetailsSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)  # 400 with the errors
    user = serializer.save()
    return JsonResponse(
        {'message': f"Successfully made {user.first_name} {user.last_name} as {user.username}"},
        status=201,
    )


@api_view(['PATCH'])
@permission_classes([IsAuthenticated, IsAdminRole])
def update_user(request, user_id):
    user = User.objects.filter(pk=user_id).first()
    if user is None:
        return Response({"error": "User not found."}, status=status.HTTP_404_NOT_FOUND)
    serializer = serializers.UserDetailsSerializer(user, data=request.data, partial=True)
    serializer.is_valid(raise_exception=True)
    user = serializer.save()
    return JsonResponse({'message': f"Successfully updated {user.first_name} {user.last_name}"}, status=200)


@api_view(['DELETE'])
@permission_classes([IsAuthenticated, IsAdminRole])
def delete_user(request, user_id, pf=None):
    # `pf` is accepted for the old URL but no longer required: users without
    # more_user_details (e.g. created with createsuperuser) can be deleted too.
    user = User.objects.filter(pk=user_id).first()
    if user is None:
        return Response({"error": "User not found."}, status=status.HTTP_404_NOT_FOUND)
    if user.pk == request.user.pk:
        return Response({"error": "You cannot delete your own account."}, status=status.HTTP_400_BAD_REQUEST)
    if get_role(user) == 'Admin' and not serializers.other_admins_exist(user):
        return Response({"error": "You cannot delete the last administrator."}, status=status.HTTP_400_BAD_REQUEST)

    name = f"{user.first_name} {user.last_name}".strip() or user.username
    user.delete()
    return JsonResponse({"success": f"Successfully deleted {name}"}, status=200)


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
            messages.error(request, "Invalid Username or Password")
            # Post/Redirect/Get: refreshing the page never re-sends the password.
            return redirect(request.get_full_path())

        ratelimit.reset('login-user', user_key)
        login(request, user)

        details = getattr(user, 'more_user_details', None) if hasattr(user, 'more_user_details') else None
        if details is not None and details.must_change_password:
            return redirect('first_time_password_change')

        next_url = _safe_next(request)
        if next_url:
            return redirect(next_url)
        if get_role(user) == 'Admin':
            return redirect('admin_directory_page')
        return redirect('pending_claims_page')

    if request.user.is_authenticated and request.GET.get('next') is None:
        return redirect('admin_directory_page' if is_admin(request.user) else 'pending_claims_page')
    return render(request, 'login_page.html', {"next": _safe_next(request) or ""})


@require_GET
@login_required(login_url='login_page')
@user_passes_test(is_admin, login_url='login_page')
def admin_directory_page(request):
    details = getattr(request.user, 'more_user_details', None)
    return render(request, 'admin_directory_page.html', {
        "name_initials": _initials(request.user),
        "role": get_role(request.user) or "-",
        "pf": getattr(details, 'pf', None) or "-",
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
