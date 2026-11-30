from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers

from .models import Claim, Credit_LifeDetail, MotorDetail, Non_MotorDetail

# Nullable fields where an empty string from an HTML input means "cleared".
NULLABLE_EMPTY_AS_NONE = (
    'date_fully_documented', 'closure_date', 'date_dv_issued', 'date_dv_returned',
    'sub_status', 'sum_insured', 'dv_amount', 'amount_paid',
)

# Fields the client may never write directly.
CLAIM_READ_ONLY_FIELDS = ('id', 'tat_cl', 'tat_dv', 'created_at', 'updated_at')

MONEY_FIELD_KWARGS = {'min_value': 0, 'required': False, 'allow_null': True}


class MotorDetailSerializer(serializers.ModelSerializer):
    class Meta:
        model = MotorDetail
        exclude = ('claim',)


class Non_MotorDetailSerializer(serializers.ModelSerializer):
    class Meta:
        model = Non_MotorDetail
        exclude = ('claim',)


class Credit_LifeDetailSerializer(serializers.ModelSerializer):
    class Meta:
        model = Credit_LifeDetail
        exclude = ('claim',)


class BaseClaimSerializer(serializers.ModelSerializer):
    """Shared create/update/validation logic for the three claim categories.

    Subclasses set `category`, `detail_field` (the related_name) and
    `detail_model`.
    """
    category_value = None
    detail_field = None
    detail_model = None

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
            # Never let the client write these, even if sent.
            for key in CLAIM_READ_ONLY_FIELDS:
                data.pop(key, None)
            detail = data.get(self.detail_field)
            if isinstance(detail, dict):
                detail = {k: (None if isinstance(v, str) and v.strip() == '' and k == 'assessor' else v)
                          for k, v in detail.items()}
                data[self.detail_field] = detail
        return super().to_internal_value(data)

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
            # whose inputs changed, so legacy rows can still be edited.
            return instance is None or any(n in attrs for n in names)

        errors = {}
        intimation = current('intimation_date')
        loss = current('date_of_loss')
        closure = current('closure_date')
        dv_issued = current('date_dv_issued')
        dv_returned = current('date_dv_returned')
        status = current('status')

        if loss and intimation and loss > intimation and touched('date_of_loss', 'intimation_date'):
            errors['date_of_loss'] = 'The date of loss cannot be after the intimation date.'
        if closure and intimation and closure < intimation and touched('closure_date', 'intimation_date'):
            errors['closure_date'] = 'The closure date cannot be before the intimation date.'
        if dv_issued and intimation and dv_issued < intimation and touched('date_dv_issued', 'intimation_date'):
            errors['date_dv_issued'] = 'The DV issue date cannot be before the intimation date.'
        if dv_returned and dv_issued and dv_returned < dv_issued and touched('date_dv_returned', 'date_dv_issued'):
            errors['date_dv_returned'] = 'The DV return date cannot be before the DV issue date.'
        if status == 'Closed' and not closure and touched('status', 'closure_date'):
            errors['closure_date'] = 'A closed claim must have a closure date.'

        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    # ---- persistence ---------------------------------------------------------
    def create(self, validated_data):
        detail_data = validated_data.pop(self.detail_field, None)
        if not detail_data:
            raise serializers.ValidationError({self.detail_field: ['This field is required.']})
        with transaction.atomic():  # claim + detail row are saved together or not at all
            claim = Claim.objects.create(**validated_data)
            self.detail_model.objects.create(claim=claim, **detail_data)
        return claim

    def update(self, instance, validated_data):
        detail_data = validated_data.pop(self.detail_field, None)
        validated_data.pop('category', None)  # immutable after creation
        with transaction.atomic():
            for key, value in validated_data.items():
                setattr(instance, key, value)
            instance.save()
            if detail_data:
                try:
                    detail_instance = getattr(instance, self.detail_field)
                except self.detail_model.DoesNotExist:
                    detail_instance = self.detail_model(claim=instance)
                for key, value in detail_data.items():
                    setattr(detail_instance, key, value)
                try:
                    detail_instance.full_clean(exclude=['claim'])
                except DjangoValidationError as exc:
                    raise serializers.ValidationError({self.detail_field: exc.message_dict})
                detail_instance.save()
        return instance


class ClaimMotorSerializer(BaseClaimSerializer):
    category_value = 'Motor'
    detail_field = 'motor_details'
    detail_model = MotorDetail
    motor_details = MotorDetailSerializer(required=True, partial=True)

    class Meta(BaseClaimSerializer.Meta):
        pass


class ClaimNon_MotorSerializer(BaseClaimSerializer):
    category_value = 'Non_Motor'
    detail_field = 'non_motor_details'
    detail_model = Non_MotorDetail
    non_motor_details = Non_MotorDetailSerializer(required=True, partial=True)

    class Meta(BaseClaimSerializer.Meta):
        pass


class ClaimCredit_LifeSerializer(BaseClaimSerializer):
    category_value = 'Credit_Life'
    detail_field = 'credit_life_details'
    detail_model = Credit_LifeDetail
    credit_life_details = Credit_LifeDetailSerializer(required=True, partial=True)

    class Meta(BaseClaimSerializer.Meta):
        pass


SERIALIZER_BY_CATEGORY = {
    'Motor': ClaimMotorSerializer,
    'Non_Motor': ClaimNon_MotorSerializer,
    'Credit_Life': ClaimCredit_LifeSerializer,
}
