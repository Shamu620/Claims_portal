from django.contrib import admin

from .models import MoreUserDetails


@admin.register(MoreUserDetails)
class MoreUserDetailsAdmin(admin.ModelAdmin):
    list_display = ('details', 'role', 'pf', 'must_change_password')
    list_filter = ('role', 'must_change_password')
    search_fields = ('pf', 'details__username', 'details__email', 'details__first_name', 'details__last_name')
