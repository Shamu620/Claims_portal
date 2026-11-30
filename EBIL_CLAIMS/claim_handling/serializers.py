"""Validation for claims. The ONE place that decides whether claim data is valid.

Used by the JSON API, the htmx forms, the Excel import and the admin (all via
services.py). Reference values are accepted by name and resolved against the
reference tables; inactive values are refused for new or changed data.
"""
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from .models import (
    SUB_STATUS_BY_STATUS,
    Assessor,
    Branch,
    Category,
    Circumstance,
    Claim,
    ClaimTrigger,
    CoverType,
    Credit_LifeDetail,
    Handler,
    MotorClass,
    MotorDetail,
    Non_MotorDetail,
    Status,
    SubStatus,
    Underwriter,
)

# Nullable fields where an empty string from an HTML input means "cleared".
NULLABLE_EMPTY_AS_NONE = (
    'date_fully_documented', 'closure_date', 'date_dv_issued', 'date_dv_returned',
    'sum_insured', 'dv_amount', 'amount_paid', 'sub_status',
)

# Fields the client may never write directly.
CLAIM_READ_ONLY_FIELDS = ('id', 'tat_cl', 'tat_dv', 'created_at', 'updated_at', 'created_by', 'updated_by',
                          'deleted_at', 'deleted_by')

MONEY_FIELD_KWARGS = {'min_value': 0, 'required': False, 'allow_null': True, 'max_digits': 15, 'decimal_places': 2}

# Human labels for every editable field (forms, history, errors, exports).
FIELD_LABELS = {
    'category': 'Category', 'name_of_insured': 'Name of insured', 'intimation_date': 'Intimation date',
    'date_of_loss': 'Date of loss', 'documented': 'Documented', 'date_fully_documented': 'Date fully documented',
    'underwriter': 'Underwriter', 'branch': 'Branch', 'handler': 'Handler', 'status': 'Status',
    'sub_status': 'Sub-status', 'notes': 'Notes', 'closure_date': 'Closure date', 'circumstance': 'Circumstance',
    'sum_insured': 'Sum insured', 'date_dv_issued': 'Date DV issued', 'dv_amount': 'DV amount',
    'date_dv_returned': 'Date DV returned', 'amount_paid': 'Amount paid',
    'registration_number': 'Registration number', 'motor_class': 'Motor class', 'assessor': 'Assessor',
    'cover_type': 'Cover type', 'claim_trigger': 'Claim trigger',
}


class ReferenceField(serializers.SlugRelatedField):
    """A reference value given by name (case-insensitive). Inactive values are
    refused unless they are already stored on the claim (legacy rows stay editable)."""

    default_error_messages = {
        'does_not_exist': '"{value}" is not in the list of allowed values.',
        'inactive': '"{value}" is no longer in use. Please choose another value.',
        'invalid': 'Invalid value.',
    }

    def __init__(self, model, **kwargs):
        self.model = model
        kwargs.setdefault('queryset', model.objects.all())
        super().__init__(slug_field='name', **kwargs)

    def get_queryset(self):
        return self.model.objects.all()

    def lookup(self, name):
        return self.get_queryset().filter(name__iexact=' '.join(str(name).split())).first()

    def to_internal_value(self, data):
        if isinstance(data, self.model):
            ref = data
        else:
            if not isinstance(data, str) or not data.strip():
                self.fail('invalid')
            ref = self.lookup(data)
            if ref is None:
                self.fail('does_not_exist', value=str(data)[:100])
        if not ref.is_active and not self._is_current_value(ref):
            self.fail('inactive', value=ref.name)
        return ref

    def _is_current_value(self, ref):
        """True if `ref` is the value already stored on the object being edited."""
        owner = self.parent
        instance = getattr(owner, 'instance', None)
        if instance is None and owner is not None and getattr(owner, 'parent', None) is not None:
            claim = getattr(owner.parent, 'instance', None)  # nested detail serializer
            try:
                instance = getattr(claim, owner.field_name, None) if claim is not None else None
            except Exception:  # detail row missing
                instance = None
        current_id = getattr(instance, f'{self.field_name}_id', None) if instance is not None else None
        return current_id is not None and current_id == ref.pk


class CircumstanceField(ReferenceField):
    """Circumstances belong to one category; resolve within the claim's category."""

    def __init__(self, **kwargs):
        super().__init__(Circumstance, **kwargs)

    def get_queryset(self):
        category = getattr(self.parent, 'category_value', None)
        qs = Circumstance.objects.all()
        return qs.filter(category=category) if category else qs


class MotorDetailSerializer(serializers.ModelSerializer):
    motor_class = ReferenceField(MotorClass)
    assessor = ReferenceField(Assessor, required=False, allow_null=True)

    class Meta:
        model = MotorDetail
        exclude = ('claim',)

    def to_internal_value(self, data):
        if isinstance(data, dict) and isinstance(data.get('assessor'), str) and not data['assessor'].strip():
            data = {**data, 'assessor': None}
        return super().to_internal_value(data)

    def validate_registration_number(self, value):
        value = ''.join((value or '').split()).upper()
        if not value:
            raise serializers.ValidationError('This field may not be blank.')
        return value


class Non_MotorDetailSerializer(serializers.ModelSerializer):
    cover_type = ReferenceField(CoverType)

    class Meta:
        model = Non_MotorDetail
        exclude = ('claim',)


class Credit_LifeDetailSerializer(serializers.ModelSerializer):
    claim_trigger = ReferenceField(ClaimTrigger)

    class Meta:
        model = Credit_LifeDetail
        exclude = ('claim',)


class BaseClaimSerializer(serializers.ModelSerializer):
    """Shared validation for the three claim categories.

    Subclasses set `category_value`, `detail_field` (the related_name) and
    `detail_model`. Persistence (and history) lives in services.py.
    """
    category_value = None
    detail_field = None
    detail_model = None

    underwriter = ReferenceField(Underwriter)
    branch = ReferenceField(Branch)
    handler = ReferenceField(Handler)
    circumstance = CircumstanceField()
    sub_status = serializers.ChoiceField(choices=SubStatus.choices)
    status = serializers.ChoiceField(choices=Status.choices)
    notes = serializers.CharField(required=False, allow_blank=True, allow_null=True, max_length=5000)

    class Meta:
        model = Claim
        fields = '__all__'
        read_only_fields = CLAIM_READ_ONLY_FIELDS
        extra_kwargs = {
            'sum_insured': MONEY_FIELD_KWARGS,
            'dv_amount': MONEY_FIELD_KWARGS,
            'amount_paid': MONEY_FIELD_KWARGS,
        }

    # ---- input normalisation -------------------------------------------------
    def to_internal_value(self, data):
        if hasattr(data, 'copy'):
            data = data.copy()
        if isinstance(data, dict):
            for key in NULLABLE_EMPTY_AS_NONE:
                if key in data and isinstance(data[key], str) and data[key].strip() == '':
                    data[key] = None
            for key in CLAIM_READ_ONLY_FIELDS:  # never let the client write these
                data.pop(key, None)
            if isinstance(data.get('name_of_insured'), str):
                data['name_of_insured'] = ' '.join(data['name_of_insured'].split())
        return super().to_internal_value(data)

    def validate_notes(self, value):
        return value or ''

    def validate_category(self, value):
        if value != self.category_value:
            raise serializers.ValidationError(f"Category must be '{self.category_value}'.")
        if self.instance is not None and value != self.instance.category:
            raise serializers.ValidationError('The category of an existing claim cannot be changed.')
        return value

    # ---- cross-field validation ---------------------------------------------
    def validate(self, attrs):
        instance = self.instance

        def current(name):
            if name in attrs:
                return attrs[name]
            return getattr(instance, name, None) if instance is not None else None

        def touched(*names):
            # On create, validate everything. On update, only re-validate rules
            # whose inputs changed.
            return instance is None or any(n in attrs for n in names)

        errors = {}
        intimation = current('intimation_date')
        loss = current('date_of_loss')
        closure = current('closure_date')
        dv_issued = current('date_dv_issued')
        dv_returned = current('date_dv_returned')
        status = current('status')
        sub_status = current('sub_status')

        if loss and intimation and loss > intimation and touched('date_of_loss', 'intimation_date'):
            errors['date_of_loss'] = 'The date of loss cannot be after the intimation date.'
        if closure and intimation and closure < intimation and touched('closure_date', 'intimation_date'):
            errors['closure_date'] = 'The closure date cannot be before the intimation date.'
        if dv_issued and intimation and dv_issued < intimation and touched('date_dv_issued', 'intimation_date'):
            errors['date_dv_issued'] = 'The DV issue date cannot be before the intimation date.'
        if dv_returned and dv_issued and dv_returned < dv_issued and touched('date_dv_returned', 'date_dv_issued'):
            errors['date_dv_returned'] = 'The DV return date cannot be before the DV issue date.'
        if status == Status.CLOSED and not closure and touched('status', 'closure_date'):
            errors['closure_date'] = 'A closed claim must have a closure date.'
        if touched('status', 'sub_status') and status:
            allowed = SUB_STATUS_BY_STATUS.get(Status(status), ())
            if not sub_status:
                errors['sub_status'] = 'Please choose a sub-status.'
            elif sub_status not in allowed:
                errors['sub_status'] = (f'"{sub_status}" is not a valid sub-status for a {status.lower()} claim. '
                                        f'Choose one of: {", ".join(allowed)}.')
        if instance is None and not attrs.get(self.detail_field):
            errors[self.detail_field] = ['This field is required.']

        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    def detail_instance_for(self, claim):
        try:
            return getattr(claim, self.detail_field)
        except self.detail_model.DoesNotExist:
            return self.detail_model(claim=claim)

    @staticmethod
    def django_errors(exc):
        """Convert a Django ValidationError into DRF's {field: [messages]} shape."""
        if hasattr(exc, 'message_dict'):
            return {('non_field_errors' if k == '__all__' else k): v for k, v in exc.message_dict.items()}
        return {'non_field_errors': list(exc.messages)}

    # Persistence is in services.py so every entry point records history and
    # applies the state machine. These guard against accidental direct use.
    def create(self, validated_data):  # pragma: no cover - services.create_claim is the entry point
        raise NotImplementedError('Use claim_handling.services.create_claim')

    def update(self, instance, validated_data):  # pragma: no cover
        raise NotImplementedError('Use claim_handling.services.update_claim')


class ClaimMotorSerializer(BaseClaimSerializer):
    category_value = Category.MOTOR
    detail_field = 'motor_details'
    detail_model = MotorDetail
    motor_details = MotorDetailSerializer(required=False, partial=True)

    class Meta(BaseClaimSerializer.Meta):
        pass


class ClaimNon_MotorSerializer(BaseClaimSerializer):
    category_value = Category.NON_MOTOR
    detail_field = 'non_motor_details'
    detail_model = Non_MotorDetail
    non_motor_details = Non_MotorDetailSerializer(required=False, partial=True)

    class Meta(BaseClaimSerializer.Meta):
        pass


class ClaimCredit_LifeSerializer(BaseClaimSerializer):
    category_value = Category.CREDIT_LIFE
    detail_field = 'credit_life_details'
    detail_model = Credit_LifeDetail
    credit_life_details = Credit_LifeDetailSerializer(required=False, partial=True)

    class Meta(BaseClaimSerializer.Meta):
        pass


SERIALIZER_BY_CATEGORY = {
    Category.MOTOR.value: ClaimMotorSerializer,
    Category.NON_MOTOR.value: ClaimNon_MotorSerializer,
    Category.CREDIT_LIFE.value: ClaimCredit_LifeSerializer,
}

__all__ = ['SERIALIZER_BY_CATEGORY', 'FIELD_LABELS', 'DjangoValidationError']
