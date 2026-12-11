"""Django admin for claims.

Claims are edited only in the portal (services.py applies the state machine,
history and permissions). Here admins can inspect every claim, including
soft-deleted ones, and soft-delete or restore them. Hard delete is disabled.
"""
from django.contrib import admin, messages

from . import services
from .models import (
    Assessor,
    Branch,
    Circumstance,
    Claim,
    ClaimHistory,
    ClaimTrigger,
    CoverType,
    Credit_LifeDetail,
    ExportJob,
    Handler,
    ImportBatch,
    MotorClass,
    MotorDetail,
    Non_MotorDetail,
    Underwriter,
)


class _ReadOnlyInline(admin.StackedInline):
    can_delete = False
    extra = 0
    max_num = 0

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class MotorDetailInline(_ReadOnlyInline):
    model = MotorDetail


class Non_MotorDetailInline(_ReadOnlyInline):
    model = Non_MotorDetail


class Credit_LifeDetailInline(_ReadOnlyInline):
    model = Credit_LifeDetail


class DeletedFilter(admin.SimpleListFilter):
    title = 'deleted'
    parameter_name = 'deleted'

    def lookups(self, request, model_admin):
        return (('no', 'Not deleted'), ('yes', 'Deleted'))

    def queryset(self, request, queryset):
        if self.value() == 'yes':
            return queryset.filter(deleted_at__isnull=False)
        if self.value() == 'no':
            return queryset.filter(deleted_at__isnull=True)
        return queryset


@admin.register(Claim)
class ClaimAdmin(admin.ModelAdmin):
    list_display = ('id', 'category', 'name_of_insured', 'status', 'sub_status', 'intimation_date',
                    'closure_date', 'underwriter', 'handler', 'branch', 'deleted_at')
    list_display_links = ('id', 'name_of_insured')
    list_filter = (DeletedFilter, 'category', 'status', 'sub_status', 'branch', 'underwriter')
    list_select_related = ('underwriter', 'handler', 'branch')
    search_fields = ('name_of_insured', 'motor_details__registration_number', 'id')
    date_hierarchy = 'intimation_date'
    list_per_page = 50
    actions = ['restore_selected', 'soft_delete_selected']

    def get_queryset(self, request):
        return Claim.all_objects.select_related('underwriter', 'handler', 'branch', 'circumstance')

    def get_readonly_fields(self, request, obj=None):
        return [f.name for f in Claim._meta.fields]

    def has_add_permission(self, request):
        return False  # lodge claims in the portal (validation, history, defaults)

    def has_delete_permission(self, request, obj=None):
        return False  # soft delete only (see actions)

    def get_inlines(self, request, obj):
        if obj is None:
            return []
        return {'Motor': [MotorDetailInline], 'Non_Motor': [Non_MotorDetailInline],
                'Credit_Life': [Credit_LifeDetailInline]}.get(obj.category, [])

    def _run(self, request, queryset, func, verb):
        done, failed = 0, []
        for claim in queryset:
            try:
                func(claim.pk, request.user)
                done += 1
            except services.ServiceError as exc:
                failed.append(f'#{claim.pk}: {exc.message}')
        if done:
            self.message_user(request, f'{done} claim(s) {verb}.', messages.SUCCESS)
        for line in failed[:10]:
            self.message_user(request, line, messages.WARNING)

    @admin.action(description='Restore selected deleted claims')
    def restore_selected(self, request, queryset):
        self._run(request, queryset.filter(deleted_at__isnull=False), services.restore_claim, 'restored')

    @admin.action(description='Soft-delete selected claims (hidden, restorable)')
    def soft_delete_selected(self, request, queryset):
        self._run(request, queryset.filter(deleted_at__isnull=True),
                  lambda pk, user: services.soft_delete_claim(pk, user, reason='Deleted in Django admin'),
                  'deleted')


class ReferenceAdmin(admin.ModelAdmin):
    list_display = ('name', 'is_active', 'created_at')
    list_editable = ('is_active',)
    list_filter = ('is_active',)
    search_fields = ('name',)
    ordering = ('name',)

    def has_delete_permission(self, request, obj=None):
        return False  # claims PROTECT their values: deactivate instead


for _model in (Branch, Underwriter, MotorClass, CoverType, ClaimTrigger, Assessor):
    admin.site.register(_model, ReferenceAdmin)


@admin.register(Handler)
class HandlerAdmin(ReferenceAdmin):
    list_display = ('name', 'user', 'is_active', 'created_at')
    autocomplete_fields = ('user',)


@admin.register(Circumstance)
class CircumstanceAdmin(ReferenceAdmin):
    list_display = ('name', 'category', 'is_active', 'created_at')
    list_filter = ('category', 'is_active')
    ordering = ('category', 'name')


class _ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ClaimHistory)
class ClaimHistoryAdmin(_ReadOnlyAdmin):
    list_display = ('created_at', 'claim', 'action', 'field_label', 'old_value', 'new_value', 'user_display')
    list_filter = ('action',)
    search_fields = ('claim__id', 'user_display', 'field')
    list_select_related = ('claim',)
    date_hierarchy = 'created_at'


@admin.register(ExportJob)
class ExportJobAdmin(_ReadOnlyAdmin):
    list_display = ('created_at', 'user', 'state', 'row_count', 'file_name')
    list_filter = ('state',)


@admin.register(ImportBatch)
class ImportBatchAdmin(_ReadOnlyAdmin):
    list_display = ('created_at', 'user', 'file_name', 'state', 'valid_count', 'error_count', 'created_count')
    list_filter = ('state',)
    exclude = ('rows',)
