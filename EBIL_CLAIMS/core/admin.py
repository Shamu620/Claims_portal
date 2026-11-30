from django.contrib import admin

from .models import AuditLog, JobRun, Notification, SavedView, UserPreference


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    """Read-only: the audit log can never be edited or deleted from the admin."""
    list_display = ('created_at', 'actor_display', 'action', 'target_type', 'target_display', 'request_id')
    list_filter = ('action', 'target_type')
    search_fields = ('actor_display', 'target_display', 'target_id', 'request_id')
    date_hierarchy = 'created_at'

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'user', 'kind', 'message', 'read_at')
    list_filter = ('kind',)
    search_fields = ('message', 'user__username')


@admin.register(SavedView)
class SavedViewAdmin(admin.ModelAdmin):
    list_display = ('name', 'user', 'path', 'created_at')
    search_fields = ('name', 'user__username')


@admin.register(UserPreference)
class UserPreferenceAdmin(admin.ModelAdmin):
    list_display = ('user', 'updated_at')
    search_fields = ('user__username',)


@admin.register(JobRun)
class JobRunAdmin(admin.ModelAdmin):
    list_display = ('name', 'last_run_at', 'last_run_date')
