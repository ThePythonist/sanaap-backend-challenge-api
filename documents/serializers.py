from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from common.serializers import StrictFieldsMixin, StrictSerializer
from config.pagination import PaginatedResponseSerializer
from documents.models import Document, DocumentAuditLog, DocumentOperation
from documents.validators import SUPPORTED_TYPES


class DocumentUploadSerializer(StrictFieldsMixin, serializers.Serializer):
    title = serializers.CharField(max_length=200)
    description = serializers.CharField(required=False, allow_blank=True, max_length=10000)
    file = serializers.FileField()


class DocumentUpdateSerializer(StrictFieldsMixin, serializers.Serializer):
    title = serializers.CharField(max_length=200, required=False)
    description = serializers.CharField(required=False, allow_blank=True, max_length=10000)
    file = serializers.FileField(required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Provide metadata or a replacement file.")
        return attrs


class DocumentQuerySerializer(StrictSerializer):
    document_id = serializers.IntegerField(min_value=1, required=False)
    page = serializers.IntegerField(min_value=1, required=False)
    page_size = serializers.IntegerField(min_value=1, max_value=50, required=False)
    title = serializers.CharField(required=False, allow_blank=True, max_length=200)
    uploader_id = serializers.IntegerField(min_value=1, required=False)
    content_type = serializers.ChoiceField(choices=sorted({v[0] for v in SUPPORTED_TYPES.values()}), required=False)
    status = serializers.ChoiceField(choices=Document.Status.choices, required=False)
    created_from = serializers.DateTimeField(required=False)
    created_to = serializers.DateTimeField(required=False)
    format = serializers.CharField(required=False, allow_blank=True)

    def validate(self, attrs):
        if attrs.get("created_from") and attrs.get("created_to") and attrs["created_from"] > attrs["created_to"]:
            raise serializers.ValidationError({"created_from": "Must be earlier than created_to."})
        return attrs


class DocumentSerializer(serializers.ModelSerializer):
    uploader_id = serializers.IntegerField(read_only=True)
    modified_by_id = serializers.IntegerField(read_only=True)
    operation_status = serializers.SerializerMethodField()

    class Meta:
        model = Document
        fields = (
            "id", "title", "description", "uploader_id", "modified_by_id",
            "original_filename", "content_type", "size", "checksum", "revision",
            "status", "operation_status", "created_at", "updated_at", "deleted_at",
        )

    @extend_schema_field(serializers.ChoiceField(choices=DocumentOperation.Status.choices, allow_null=True))
    def get_operation_status(self, obj):
        if hasattr(obj, "latest_operation_status"):
            return obj.latest_operation_status
        return DocumentOperation.objects.filter(document=obj).order_by("-id").values_list("status", flat=True).first()


class OperationAcceptedSerializer(serializers.Serializer):
    document_id = serializers.IntegerField()
    operation_id = serializers.IntegerField()
    status = serializers.CharField()


class DownloadUrlSerializer(serializers.Serializer):
    url = serializers.URLField()
    expires_in = serializers.IntegerField()


class DocumentListResponseSerializer(PaginatedResponseSerializer):
    results = DocumentSerializer(many=True)


class DocumentAuditSerializer(serializers.ModelSerializer):
    actor_id = serializers.IntegerField(read_only=True)
    operation_id = serializers.IntegerField(read_only=True)

    class Meta:
        model = DocumentAuditLog
        fields = (
            "id", "document_id_snapshot", "title_snapshot", "actor_id", "operation_id",
            "action", "outcome", "revision", "details", "created_at",
        )


class DocumentAuditListResponseSerializer(PaginatedResponseSerializer):
    results = DocumentAuditSerializer(many=True)
