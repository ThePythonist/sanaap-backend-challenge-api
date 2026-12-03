from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers
from drf_spectacular.utils import extend_schema_field
from users.permissions import ROLE_CHOICES, get_effective_role

User = get_user_model()


class StrictFieldsMixin:
    def to_internal_value(self, data):
        if hasattr(data, "keys"):
            unknown = set(data.keys()) - set(self.fields)
            if unknown:
                raise serializers.ValidationError(
                    {key: "Unknown field." for key in sorted(unknown)}
                )
        return super().to_internal_value(data)


class StrictSerializer(StrictFieldsMixin, serializers.Serializer):
    pass


class SafeUserSerializer(serializers.ModelSerializer):
    role = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ("id", "username", "role", "first_name", "last_name", "email")

    @extend_schema_field(serializers.ChoiceField(choices=ROLE_CHOICES, allow_null=True))
    def get_role(self, obj):
        return get_effective_role(obj)


class UserCreateSerializer(StrictFieldsMixin, serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    role = serializers.ChoiceField(choices=ROLE_CHOICES)

    class Meta:
        model = User
        fields = ("username", "password", "role", "first_name", "last_name", "email")

    def to_internal_value(self, data):
        username = data.get("username") if hasattr(data, "get") else None
        if isinstance(username, str):
            data = data.copy()
            data["username"] = User.normalize_username(username)
        return super().to_internal_value(data)

    def validate(self, attrs):
        candidate = User(
            username=attrs["username"],
            first_name=attrs.get("first_name", ""),
            last_name=attrs.get("last_name", ""),
            email=attrs.get("email", ""),
        )
        try:
            validate_password(attrs["password"], user=candidate)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"password": exc.messages}) from exc
        return attrs


class RoleAssignmentSerializer(StrictSerializer):
    role = serializers.ChoiceField(choices=ROLE_CHOICES)


class UserIdQuerySerializer(serializers.Serializer):
    user_id = serializers.IntegerField(min_value=1, required=False)

    def validate(self, attrs):
        unknown = set(self.initial_data) - {"user_id", "format"}
        if unknown:
            raise serializers.ValidationError({key: "Unknown query parameter." for key in unknown})
        return attrs


class UserListQuerySerializer(StrictSerializer):
    user_id = serializers.IntegerField(min_value=1, required=False)
    page = serializers.CharField(required=False, allow_blank=True)
    page_size = serializers.CharField(required=False, allow_blank=True)
    format = serializers.CharField(required=False, allow_blank=True)


class UserListResponseSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    total_pages = serializers.IntegerField()
    current_page = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)
    results = SafeUserSerializer(many=True)
