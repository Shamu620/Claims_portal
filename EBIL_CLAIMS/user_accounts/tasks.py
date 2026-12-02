"""Email jobs (django.tasks). Secrets (OTP codes, temporary passwords) are
generated INSIDE the task, so they never appear in task arguments or in the
task table of the database backend."""
import logging
import secrets
import string
from datetime import timedelta

from django.contrib.auth import password_validation
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.tasks import task
from django.utils import timezone

from .models import MoreUserDetails, Otp

logger = logging.getLogger(__name__)

TEMPORARY_PASSWORD_LIFETIME = timedelta(hours=24)


def generate_temporary_password(user):
    alphabet = string.ascii_letters + string.digits + "!#$%&*+-=?@^_"
    for _ in range(20):
        candidate = ''.join(secrets.choice(alphabet) for _ in range(12))
        try:
            password_validation.validate_password(candidate, user=user)
            return candidate
        except DjangoValidationError:
            continue
    return secrets.token_urlsafe(12)


@task()
def send_otp_email(user_id):
    """Create a fresh hashed OTP for the user and email the code."""
    user = User.objects.filter(pk=user_id, is_active=True).first()
    if user is None or not user.email:
        return False
    code = f"{secrets.randbelow(1_000_000):06d}"
    with transaction.atomic():
        Otp.objects.filter(email__iexact=user.email).delete()
        otp = Otp(email=user.email)
        otp.set_code(code)
        otp.save()
    try:
        send_mail(
            subject="Claims Portal Password Recovery",
            message=(
                f"Hello {user.first_name},\n\n"
                f"Your one-time password (OTP) is {code}.\n"
                "This code will expire in 10 minutes. Please do not share this code with anyone.\n"
                "If you did not request this, please ignore this email.\n\n"
                "Best regards,\nClaims Portal Support"
            ),
            from_email=None, recipient_list=[user.email], fail_silently=False,
        )
    except Exception:
        logger.exception("Failed to send the OTP email")
        return False
    return True


@task()
def send_temporary_password(user_id, reason='forgot'):
    """Generate a temporary password, email it, and ONLY THEN set it.

    If the email fails, the old password keeps working, so nobody is locked out.
    Returns True when the password was changed.
    """
    user = User.objects.filter(pk=user_id, is_active=True).first()
    if user is None or not user.email:
        return False
    temporary_password = generate_temporary_password(user)
    intro = ("We received a request to reset the password for your Claims portal account."
             if reason == 'forgot' else "An administrator has reset the password for your Claims portal account.")
    try:
        send_mail(
            subject="Your Temporary Claims Portal Password",
            message=(
                f"Hello {user.first_name},\n\n{intro}\n"
                f"Your temporary password is: {temporary_password}\n"
                "For security purposes, this password is valid for the next 24 hours only.\n"
                "Log in with your email address and this temporary password; you will then be asked "
                "to set a new password.\n"
                "If you did not request this password reset, contact our support team immediately.\n\n"
                "Best regards,\nClaims Portal Support"
            ),
            from_email=None, recipient_list=[user.email], fail_silently=False,
        )
    except Exception:
        logger.exception("Failed to send the temporary password email")
        return False
    with transaction.atomic():
        user.set_password(temporary_password)
        user.save(update_fields=['password'])
        MoreUserDetails.objects.filter(details=user).update(
            must_change_password=True,
            temporary_password_expires_at=timezone.now() + TEMPORARY_PASSWORD_LIFETIME,
        )
        Otp.objects.filter(email__iexact=user.email).delete()
    return True
