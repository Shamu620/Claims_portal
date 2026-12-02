from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    """Who did what to which non-claim object (users, reference lists, imports).

    Claim field changes live in claim_handling.ClaimHistory.
    """
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name='+')
    actor_display = models.CharField(max_length=150, blank=True)
    action = models.CharField(max_length=50)
    target_type = models.CharField(max_length=50)
    target_id = models.CharField(max_length=50, blank=True)
    target_display = models.CharField(max_length=200, blank=True)
    details = models.JSONField(default=dict, blank=True)
    request_id = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at', '-id']
        indexes = [models.Index(fields=['target_type', 'target_id'], name='audit_target_idx')]

    def __str__(self):
        return f'{self.created_at:%Y-%m-%d %H:%M} {self.actor_display} {self.action} {self.target_display}'


class UserPreference(models.Model):
    """Remembered per-user settings: density, visible columns, page size, theme, default filters."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True,
                                related_name='preference')
    data = models.JSONField(default=dict, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    ALLOWED_KEYS = {
        'density': {'compact', 'comfortable'},
        'theme': {'light', 'dark', 'system'},
        'page_size': {25, 50, 100, 200},
        'sidebar': {'expanded', 'collapsed'},
        'digest': {True, False},
    }

    @classmethod
    def for_user(cls, user):
        if not getattr(user, 'is_authenticated', False):
            return {}
        pref = cls.objects.filter(user=user).only('data').first()
        return pref.data if pref else {}


class SavedView(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='saved_views')
    name = models.CharField(max_length=60)
    path = models.CharField(max_length=200)
    query = models.CharField(max_length=1000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        constraints = [models.UniqueConstraint(fields=['user', 'name'], name='savedview_user_name_uniq')]

    @property
    def url(self):
        return f'{self.path}?{self.query}' if self.query else self.path


class Notification(models.Model):
    class Kind(models.TextChoices):
        ASSIGNED = 'assigned', 'Claim assigned to you'
        OVERDUE = 'overdue', 'Claim pending over 15 days'
        EXPORT = 'export', 'Export ready'
        SYSTEM = 'system', 'System'

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='notifications')
    kind = models.CharField(max_length=20, choices=Kind.choices)
    message = models.CharField(max_length=300)
    url = models.CharField(max_length=300, blank=True)
    claim_id = models.IntegerField(null=True, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        indexes = [models.Index(fields=['user', 'read_at', '-created_at'], name='notif_user_unread_idx')]
        constraints = [
            # One "over 15 days" notification per claim per user.
            models.UniqueConstraint(fields=['user', 'kind', 'claim_id'], condition=models.Q(kind='overdue'),
                                    name='notif_overdue_once'),
        ]


class JobRun(models.Model):
    """Last successful run of each scheduled job (makes them idempotent)."""
    name = models.CharField(max_length=60, primary_key=True)
    last_run_at = models.DateTimeField()
    last_run_date = models.DateField()
