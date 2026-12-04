from django.db.models import OuterRef, Subquery
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, PolymorphicProxySerializer, extend_schema
from rest_framework.exceptions import NotFound, UnsupportedMediaType, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from config.pagination import StandardResultsSetPagination
from documents.models import Document, DocumentAuditLog, DocumentOperation
from documents.serializers import (
    DocumentAuditListResponseSerializer,
    DocumentAuditSerializer,
    DocumentListResponseSerializer,
    DocumentQuerySerializer,
    DocumentSerializer,
    DocumentUpdateSerializer,
    DocumentUploadSerializer,
    DownloadUrlSerializer,
    OperationAcceptedSerializer,
)
from documents.services import accept_delete, accept_upload, audit, update_metadata
from documents.utils import idempotency_key, signed_download_url, stage_upload
from users.permissions import ADMIN, EDITOR, VIEWER, HasRole

READERS = (ADMIN, EDITOR, VIEWER)
EDITORS = (ADMIN, EDITOR)


class DocumentView(APIView):
    permission_classes = (IsAuthenticated, HasRole)
    parser_classes = (MultiPartParser, FormParser, JSONParser)
    required_roles = {"GET": READERS, "POST": EDITORS, "PATCH": EDITORS, "DELETE": (ADMIN,)}

    @extend_schema(
        parameters=[DocumentQuerySerializer],
        responses={200: PolymorphicProxySerializer(
            component_name="DocumentLookupResponse",
            serializers=[DocumentSerializer, DocumentListResponseSerializer],
            resource_type_field_name=None,
        ), 400: OpenApiResponse(description="Invalid filters."),
            403: OpenApiResponse(description="A DMS reader role is required."),
            404: OpenApiResponse(description="Document not found.")},
    )
    def get(self, request):
        query = DocumentQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        params = query.validated_data
        latest_operation = DocumentOperation.objects.filter(document_id=OuterRef("pk")).order_by("-id").values(
            "status")[:1]
        queryset = Document.objects.annotate(latest_operation_status=Subquery(latest_operation)).exclude(
            status=Document.Status.DELETED
        ).order_by("id")
        document_id = params.get("document_id")
        if document_id is not None:
            try:
                document = queryset.get(pk=document_id)
            except Document.DoesNotExist as exc:
                raise NotFound("Document not found.") from exc
            audit(
                document, actor=request.user,
                action=DocumentAuditLog.Action.METADATA_READ, outcome=DocumentAuditLog.Outcome.SUCCEEDED,
            )
            return Response(DocumentSerializer(document).data)

        filters = {
            field: params[field] for field in ("uploader_id", "content_type", "status") if field in params
        }
        if filters:
            queryset = queryset.filter(**filters)
        if params.get("title"):
            queryset = queryset.filter(title__icontains=params["title"])
        if params.get("created_from"):
            queryset = queryset.filter(created_at__gte=params["created_from"])
        if params.get("created_to"):
            queryset = queryset.filter(created_at__lte=params["created_to"])
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        audit(
            page, actor=request.user,
            action=DocumentAuditLog.Action.METADATA_READ, outcome=DocumentAuditLog.Outcome.SUCCEEDED,
        )
        return paginator.get_paginated_response(DocumentSerializer(page, many=True).data)

    @extend_schema(
        parameters=[OpenApiParameter(
            name="Idempotency-Key", type=str, location=OpenApiParameter.HEADER, required=True,
            description="User-scoped key used to replay an identical upload request.",
        )],
        request={"multipart/form-data": DocumentUploadSerializer},
        responses={202: OpenApiResponse(response=OperationAcceptedSerializer,
                                        description="Upload accepted; an identical key and payload replays this response."),
                   400: OpenApiResponse(description="Invalid metadata or file."),
                   409: OpenApiResponse(description="Key conflict, busy document, or unavailable document."),
                   413: OpenApiResponse(description="Request or file exceeds the configured limit."),
                   415: OpenApiResponse(description="Upload must use multipart/form-data."),
                   403: OpenApiResponse(description="Editor or administrator access required.")},
    )
    def post(self, request):
        if (request.content_type or "").split(";", 1)[0].strip().lower() != "multipart/form-data":
            raise UnsupportedMediaType(request.content_type or "unknown")
        key = idempotency_key(request)
        serializer = DocumentUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        upload = serializer.validated_data.pop("file")
        staged = stage_upload(upload, declared_type=upload.content_type)
        payload, status_code = accept_upload(
            user=request.user,
            staged=staged,
            title=serializer.validated_data["title"],
            description=serializer.validated_data.get("description", ""),
            idempotency_key=key,
        )
        return Response(payload, status=status_code)

    @extend_schema(
        parameters=[OpenApiParameter(
            name="document_id", type=int, location=OpenApiParameter.QUERY, required=True,
            description="Document being updated.",
        ), OpenApiParameter(
            name="Idempotency-Key", type=str, location=OpenApiParameter.HEADER, required=False,
            description="Required when the multipart body includes a replacement file; omit for metadata-only JSON or multipart updates.",
        )],
        request={
            "application/json": DocumentUpdateSerializer,
            "multipart/form-data": DocumentUpdateSerializer,
        },
        responses={200: DocumentSerializer, 202: OperationAcceptedSerializer,
                   400: OpenApiResponse(description="Invalid input."),
                   404: OpenApiResponse(description="Document not found."),
                   403: OpenApiResponse(description="Editor or administrator access required."),
                   409: OpenApiResponse(description="Key conflict, document is busy, or unavailable."),
                   413: OpenApiResponse(description="Request or replacement exceeds the configured limit."),
                   415: OpenApiResponse(description="Use application/json or multipart/form-data.")},
    )
    def patch(self, request):
        query = DocumentQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        document_id = query.validated_data.get("document_id")
        if document_id is None:
            raise ValidationError({"document_id": "This query parameter is required."})
        serializer = DocumentUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        upload = values.pop("file", None)
        if upload is None:
            document = update_metadata(user=request.user, document_id=document_id, values=values)
            return Response(DocumentSerializer(document).data)

        key = idempotency_key(request)
        staged = stage_upload(upload, declared_type=upload.content_type)
        payload, status_code = accept_upload(
            user=request.user,
            staged=staged,
            title=values.get("title"),
            description=values.get("description"),
            idempotency_key=key,
            document_id=document_id,
        )
        return Response(payload, status=status_code)

    @extend_schema(
        parameters=[OpenApiParameter(
            name="document_id", type=int, location=OpenApiParameter.QUERY, required=True,
            description="Document to delete.",
        )],
        responses={202: OperationAcceptedSerializer, 400: OpenApiResponse(description="Missing document_id."),
                   403: OpenApiResponse(description="Administrator access required."),
                   404: OpenApiResponse(description="Document not found."),
                   409: OpenApiResponse(description="Document has active work.")},
    )
    def delete(self, request):
        query = DocumentQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        document_id = query.validated_data.get("document_id")
        if document_id is None:
            raise ValidationError({"document_id": "This query parameter is required."})
        payload, status_code = accept_delete(user=request.user, document_id=document_id)
        return Response(payload, status=status_code)


class DocumentDownloadView(APIView):
    permission_classes = (IsAuthenticated, HasRole)
    required_roles = {"GET": READERS}

    @extend_schema(
        parameters=[OpenApiParameter(
            name="document_id", type=int, location=OpenApiParameter.QUERY, required=True,
            description="Document to download.",
        )],
        responses={200: DownloadUrlSerializer, 403: OpenApiResponse(description="Document role required."),
                   404: OpenApiResponse(description="Document not found or unavailable.")},
    )
    def get(self, request):
        query = DocumentQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        document_id = query.validated_data.get("document_id")
        if document_id is None:
            raise ValidationError({"document_id": "This query parameter is required."})
        try:
            document = Document.objects.get(pk=document_id, status=Document.Status.READY)
        except Document.DoesNotExist as exc:
            raise NotFound("Document not found or unavailable.") from exc
        url = signed_download_url(document)
        audit(
            document, actor=request.user,
            action=DocumentAuditLog.Action.DOWNLOAD, outcome=DocumentAuditLog.Outcome.SUCCEEDED,
        )
        return Response({"url": url, "expires_in": 60})


class DocumentAuditView(APIView):
    permission_classes = (IsAuthenticated, HasRole)
    required_roles = {"GET": (ADMIN,)}

    @extend_schema(
        parameters=[OpenApiParameter(
            name="document_id", type=int, location=OpenApiParameter.QUERY, required=True,
            description="Document whose audit history is returned.",
        )],
        responses={200: DocumentAuditListResponseSerializer,
                   403: OpenApiResponse(description="Administrator access required."),
                   404: OpenApiResponse(description="Document not found.")},
    )
    def get(self, request):
        query = DocumentQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        document_id = query.validated_data.get("document_id")
        if document_id is None:
            raise ValidationError({"document_id": "This query parameter is required."})
        if not Document.objects.filter(pk=document_id).exists():
            raise NotFound("Document not found.")
        queryset = DocumentAuditLog.objects.filter(document_id_snapshot=document_id).order_by("id")
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(queryset, request, view=self)
        return paginator.get_paginated_response(DocumentAuditSerializer(page, many=True).data)
