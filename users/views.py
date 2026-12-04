from django.contrib.auth import get_user_model
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    PolymorphicProxySerializer,
    extend_schema,
)
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from config.pagination import StandardResultsSetPagination
from users.permissions import ADMIN, HasRole
from users.serializers import (
    RoleAssignmentSerializer,
    SafeUserSerializer,
    UserCreateSerializer,
    UserListResponseSerializer,
    UserQuerySerializer,
)
from users.services import assign_user_role, create_user

User = get_user_model()
ADMIN_ONLY = {"GET": (ADMIN,), "POST": (ADMIN,), "PUT": (ADMIN,)}


class UserView(APIView):
    permission_classes = (IsAuthenticated, HasRole)
    required_roles = ADMIN_ONLY

    @extend_schema(
        parameters=[
            OpenApiParameter("user_id", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
            OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY),
        ],
        responses={
            200: PolymorphicProxySerializer(
                component_name="UserLookupResponse",
                serializers=[SafeUserSerializer, UserListResponseSerializer],
                resource_type_field_name=None,
            ),
            400: OpenApiResponse(description="Invalid query parameters."),
            404: OpenApiResponse(description="User not found."),
        },
    )
    def get(self, request):
        query = UserQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        user_id = query.validated_data.get("user_id")
        queryset = User.objects.order_by("id")
        if user_id is not None:
            try:
                user = queryset.get(pk=user_id)
            except User.DoesNotExist as exc:
                raise NotFound("User not found.") from exc
            return Response(SafeUserSerializer(user).data)

        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(queryset.prefetch_related("groups"), request, view=self)
        return paginator.get_paginated_response(SafeUserSerializer(page, many=True).data)

    @extend_schema(request=UserCreateSerializer,
                   responses={201: SafeUserSerializer, 400: OpenApiResponse(description="Invalid user data."),
                              403: OpenApiResponse(description="Administrator access required.")})
    def post(self, request):
        serializer = UserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        if serializer.validated_data["role"] == ADMIN and not request.user.is_superuser:
            raise PermissionDenied("Only superusers can grant the admin role.")

        user = create_user(**serializer.validated_data)
        return Response(SafeUserSerializer(user).data, status=status.HTTP_201_CREATED)


class UserRoleView(APIView):
    permission_classes = (IsAuthenticated, HasRole)
    required_roles = ADMIN_ONLY

    @extend_schema(
        parameters=[OpenApiParameter("user_id", int, OpenApiParameter.QUERY, required=True)],
        request=RoleAssignmentSerializer,
        responses={200: SafeUserSerializer, 400: OpenApiResponse(description="Invalid input."),
                   403: OpenApiResponse(description="Role change is prohibited."),
                   404: OpenApiResponse(description="User not found.")},
    )
    def put(self, request):
        query = UserQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        user_id = query.validated_data.get("user_id")
        if user_id is None:
            raise ValidationError({"user_id": "This query parameter is required."})
        serializer = RoleAssignmentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        if serializer.validated_data["role"] == ADMIN and not request.user.is_superuser:
            raise PermissionDenied("Only superusers can grant the admin role.")

        user = assign_user_role(actor=request.user, user_id=user_id, role=serializer.validated_data["role"])
        return Response(SafeUserSerializer(user).data)


class CurrentUserView(APIView):
    permission_classes = (IsAuthenticated,)

    @extend_schema(responses={200: SafeUserSerializer})
    def get(self, request):
        return Response(SafeUserSerializer(request.user).data)
