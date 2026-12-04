from django.contrib import admin
from documents.models import Document, DocumentAuditLog, DocumentOperation


@admin.register(Document)
class DocumentAdmin(admin.ModelAdmin):
    list_display = [field.name for field in Document._meta.fields]
    search_fields = ("title", "original_filename", "checksum")
    readonly_fields = [field.name for field in Document._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(DocumentOperation)
class DocumentOperationAdmin(admin.ModelAdmin):
    list_display = [field.name for field in DocumentOperation._meta.fields]
    search_fields = ("document__title", "destination_key", "safe_error")
    readonly_fields = [field.name for field in DocumentOperation._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(DocumentAuditLog)
class DocumentAuditLogAdmin(admin.ModelAdmin):
    list_display = [field.name for field in DocumentAuditLog._meta.fields]
    search_fields = ("title_snapshot", "action", "outcome")
    readonly_fields = [field.name for field in DocumentAuditLog._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
