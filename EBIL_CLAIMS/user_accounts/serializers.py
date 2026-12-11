from django.contrib.auth import password_validation
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from claim_handling.models import Branch
from core.permissions import Role
from user_accounts.models import MoreUserDetails


class MoreUserDetailsSerializer(serializers.ModelSerializer):
    # Default branch for new claims, given by name; must be an active branch.
    branch = serializers.SlugRelatedField(slug_field='name', queryset=Branch.objects.filter(is_active=True),
                                          required=False, allow_null=True)

    class Meta:
        model = MoreUserDetails
        fields = ['role', 'pf', 'branch']
        extra_kwargs = {'pf': {'validators': []}}  # uniqueness checked in the parent serializer (and by the DB)


def other_admins_exist(excluding_user):
    """True if another ACTIVE, non-deleted administrator remains."""
    return (MoreUserDetails.objects.filter(role=Role.ADMIN, deleted_at__isnull=True, details__is_active=True)
            .exclude(details=excluding_user).exists())


class UserDetailsSerializer(serializers.ModelSerializer):
    more_user_details = MoreUserDetailsSerializer(required=True)

    class Meta:
        model = User
        fields = ['id', 'username', 'first_name', 'last_name', 'email', 'password', 'more_user_details']
        read_only_fields = ['id', 'username']
        extra_kwargs = {
            'password': {'write_only': True, 'required': True, 'trim_whitespace': False},
            'first_name': {'required': True, 'allow_blank': False},
            'last_name': {'required': True, 'allow_blank': False},
            'email': {'required': True, 'allow_blank': False},
        }

    def get_fields(self):
        fields = super().get_fields()
        if self.instance is not None:
            fields['password'].required = False  # updates may leave the password unchanged
        return fields

    def validate_email(self, value):
        value = value.strip()
        qs = User.objects.filter(email__iexact=value)
        if self.instance is not None:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError('A user with this email already exists.')
        return value

    def validate_more_user_details(self, value):
        pf = (value.get('pf') or '').strip()
        if pf:
            value['pf'] = pf
            qs = MoreUserDetails.objects.filter(pf__iexact=pf)
            if self.instance is not None:
                qs = qs.exclude(details=self.instance)
            if qs.exists():
                raise ValidationError({'pf': 'A user with this PF already exists.'})
        return value

    def validate(self, attrs):
        password = attrs.get('password')
        if password:
            # Run AUTH_PASSWORD_VALIDATORS (length, common, numeric, similarity).
            candidate = User(
                username=self.instance.username if self.instance else '',
                first_name=attrs.get('first_name', getattr(self.instance, 'first_name', '')),
                last_name=attrs.get('last_name', getattr(self.instance, 'last_name', '')),
                email=attrs.get('email', getattr(self.instance, 'email', '')),
            )
            try:
                password_validation.validate_password(password, user=candidate)
            except DjangoValidationError as exc:
                raise ValidationError({'password': list(exc.messages)})

        # Never demote the last remaining admin.
        new_role = (attrs.get('more_user_details') or {}).get('role')
        if self.instance is not None and new_role and new_role != Role.ADMIN:
            current_role = getattr(getattr(self.instance, 'more_user_details', None), 'role', None)
            if current_role == Role.ADMIN and not other_admins_exist(self.instance):
                raise ValidationError({'more_user_details': {'role': 'You cannot demote the last administrator.'}})
        return attrs

    @staticmethod
    def _build_username(first_name, last_name, pf):
        return f"{first_name.strip()[0]}{last_name.strip()[0]}{pf}".upper()

    def create(self, validated_data):
        more_user_details = validated_data.pop('more_user_details')
        created_by = self.context.get('created_by')
        if created_by is not None and getattr(created_by, 'is_authenticated', False):
            more_user_details['created_by'] = created_by
        username = self._build_username(validated_data['first_name'], validated_data['last_name'],
                                        more_user_details['pf'])
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError({'username': f'The username {username} is already taken.'})
        validated_data['username'] = username
        try:
            with transaction.atomic():
                user = User.objects.create_user(**validated_data)  # hashes the password
                # Admin-issued password is temporary: force a change at first login.
                MoreUserDetails.objects.create(details=user, must_change_password=True, **more_user_details)
        except IntegrityError:
            raise ValidationError({'non_field_errors': ['A user with this username, PF or email already exists.']})
        return user

    def update(self, instance, validated_data):
        more_user_details = validated_data.pop('more_user_details', None)
        password = validated_data.pop('password', None)

        try:
            with transaction.atomic():
                for key, value in validated_data.items():
                    setattr(instance, key, value)
                if password:
                    instance.set_password(password)

                details = getattr(instance, 'more_user_details', None)
                if more_user_details:
                    if details is None:
                        details = MoreUserDetails.objects.create(details=instance, **more_user_details)
                    else:
                        for key, value in more_user_details.items():
                            setattr(details, key, value)
                if details is not None:
                    if password:
                        details.must_change_password = True  # admin reset => temporary password
                    details.save()
                # The username is NOT rebuilt here: editing a name must not change
                # someone's login silently. Users can also sign in with their email.
                instance.save()
        except IntegrityError:
            raise ValidationError({'non_field_errors': ['A user with this username, PF or email already exists.']})
        return instance
