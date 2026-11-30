from django.contrib import admin

from .models import Claim, Credit_LifeDetail, MotorDetail, Non_MotorDetail


class MotorDetailInline(admin.StackedInline):
    model = MotorDetail
    can_delete = False
    extra = 0


class Non_MotorDetailInline(admin.StackedInline):
    model = Non_MotorDetail
    can_delete = False
    extra = 0


class Credit_LifeDetailInline(admin.StackedInline):
    model = Credit_LifeDetail
    can_delete = False
    extra = 0


@admin.register(Claim)
class ClaimAdmin(admin.ModelAdmin):
    list_display = ('id', 'category', 'name_of_insured', 'status', 'sub_status', 'intimation_date',
                    'closure_date', 'underwriter', 'handler', 'branch')
    list_display_links = ('id', 'name_of_insured')
    list_filter = ('category', 'status', 'sub_status', 'branch', 'underwriter')
    search_fields = ('name_of_insured', 'motor_details__registration_number')
    readonly_fields = ('tat_cl', 'tat_dv', 'created_at', 'updated_at')
    date_hierarchy = 'intimation_date'
    list_per_page = 50

    def get_inlines(self, request, obj):
        if obj is None:
            return [MotorDetailInline, Non_MotorDetailInline, Credit_LifeDetailInline]
        return {
            'Motor': [MotorDetailInline],
            'Non_Motor': [Non_MotorDetailInline],
            'Credit_Life': [Credit_LifeDetailInline],
        }.get(obj.category, [])
