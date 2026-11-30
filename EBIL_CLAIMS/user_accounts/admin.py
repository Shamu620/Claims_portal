from django.contrib import admin

from .models import MoreUserDetails


@admin.register(MoreUserDetails)
class MoreUserDetailsAdmin(admin.ModelAdmin):
    list_display = ('details', 'role', 'pf', 'branch', 'must_change_password', 'deleted_at')
    list_filter = ('role', 'must_change_password', ('deleted_at', admin.EmptyFieldListFilter))
    search_fields = ('pf', 'details__username', 'details__email', 'details__first_name', 'details__last_name')
    list_select_related = ('details', 'branch')
    readonly_fields = ('created_by', 'deleted_at', 'temporary_password_expires_at')
    autocomplete_fields = ('details',)

    def has_delete_permission(self, request, obj=None):
        return False  # users are soft-deleted in the portal (Users -> Delete)
