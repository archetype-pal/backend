from django.contrib.auth import get_user_model, password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers
from rest_framework.authtoken.models import Token

from apps.common.permissions import capabilities
from apps.common.serializers import UserSummarySerializer

User = get_user_model()


class UserSerializer(UserSummarySerializer):
    """Full user profile — used for auth/profile responses."""

    class Meta(UserSummarySerializer.Meta):
        fields = [*UserSummarySerializer.Meta.fields, "email", "is_staff", "is_superuser"]


class UserProfileSerializer(UserSerializer):
    """The signed-in user's own profile, with what they may do by name. Gate on `capabilities`;
    the raw flags stay only until every client reads the capabilities instead."""

    capabilities = serializers.SerializerMethodField()

    class Meta(UserSerializer.Meta):
        fields = [*UserSerializer.Meta.fields, "capabilities"]
        read_only_fields = ["username", "is_staff", "is_superuser"]

    def get_capabilities(self, user) -> dict[str, bool]:
        return capabilities(user)

    def update(self, instance, validated_data):
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save(update_fields=[*validated_data])
        return instance


class UserListManagementSerializer(UserSerializer):
    class Meta(UserSerializer.Meta):
        fields = [*UserSerializer.Meta.fields, "is_active", "date_joined", "last_login"]


class UserWriteManagementSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=False, allow_blank=True)

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "email",
            "first_name",
            "last_name",
            "is_staff",
            "is_superuser",
            "is_active",
            "password",
        ]

    def validate(self, attrs):
        password = attrs.get("password")
        if password:
            current = {field: getattr(self.instance, field) for field in self.Meta.fields} if self.instance else {}
            candidate = User(**{**current, **attrs, "password": ""})
            try:
                password_validation.validate_password(password, user=candidate)
            except DjangoValidationError as exc:
                raise serializers.ValidationError({"password": list(exc.messages)}) from exc
        return attrs

    def create(self, validated_data):
        password = validated_data.pop("password", None)
        user = User(**validated_data)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save()
        return user

    @transaction.atomic
    def update(self, instance, validated_data):
        was_active = instance.is_active
        password = validated_data.pop("password", None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        update_fields = [*validated_data]
        if password:
            instance.set_password(password)
            update_fields.append("password")
        instance.save(update_fields=update_fields)
        if password or not instance.is_active or not was_active:
            Token.objects.filter(user=instance).delete()
        return instance
