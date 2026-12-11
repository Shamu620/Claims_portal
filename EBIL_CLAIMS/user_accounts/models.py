from datetime import timedelta

from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone

from core.permissions import Role

OTP_LIFETIME = timedelta(minutes=10)
OTP_MAX_ATTEMPTS = 5


class MoreUserDetails(models.Model):
    ROLE_CHOICES = Role.choices
    details = models.OneToOneField(User, on_delete=models.CASCADE, primary_key=True, related_name='more_user_details')
    role = models.CharField(max_length=10, null=False, blank=False, choices=ROLE_CHOICES)
    # Unique in the database (not just in the serializer) so concurrent requests can't create duplicates.
    pf = models.CharField(max_length=10, null=False, blank=False, unique=True)
    # True while the user holds an admin-issued or emailed temporary password.
    must_change_password = models.BooleanField(default=False)
    # When the temporary password stops working (None = no expiry).
    temporary_password_expires_at = models.DateTimeField(null=True, blank=True)
    # Default branch for new claims (smart default in the new-claim form).
    branch = models.ForeignKey('claim_handling.Branch', null=True, blank=True, on_delete=models.SET_NULL,
                               related_name='+')
    created_by = models.ForeignKey(User, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    # Soft delete: the account is hidden and disabled, never removed.
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name_plural = 'more user details'
        constraints = [
            models.CheckConstraint(condition=models.Q(role__in=Role.values), name='user_role_valid'),
        ]

    def __str__(self):
        return f"{self.details.username} ({self.role})"


class Otp(models.Model):
    id = models.AutoField(primary_key=True)
    email = models.EmailField(null=False, blank=False, db_index=True)
    # Stored hashed (like a password), never in clear text.
    otp = models.CharField(max_length=128, null=False, blank=False)
    creation_time = models.DateTimeField(auto_now_add=True, null=False, blank=False)
    attempts = models.PositiveSmallIntegerField(default=0)

    def set_code(self, raw_code):
        self.otp = make_password(str(raw_code))

    def check_code(self, raw_code):
        return bool(self.otp) and check_password(str(raw_code), self.otp)

    def is_expired(self):
        """True if the OTP is older than 10 minutes."""
        return (timezone.now() - self.creation_time) > OTP_LIFETIME

    def is_locked(self):
        return self.attempts >= OTP_MAX_ATTEMPTS

    def clear_if_expired(self):
        """Delete the OTP if it has expired. Returns True if it was removed."""
        if self.is_expired():
            self.delete()
            return True
        return False
