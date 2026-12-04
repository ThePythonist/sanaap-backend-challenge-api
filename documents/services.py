import hashlib
import json
import uuid

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound

from common.customlogs import make_log
from common.exceptions import DocumentBusy, DocumentUnavailable
from common.idempotency import reserve_idempotency_response, store_idempotency_response
from documents.models import Document, DocumentAuditLog, DocumentOperation
from documents.utils import remove_staged_file
from notifications.services import publish_document_event


def audit(documents, *, actor, action, outcome, operation=None, details=None):
    if not isinstance(documents, (list, tuple)):
        documents = [documents]
    DocumentAuditLog.objects.bulk_create(
        DocumentAuditLog(
            document=document,
            document_id_snapshot=document.pk,
            title_snapshot=document.title,
            actor=actor,
            operation=operation,
            action=action,
            outcome=outcome,
            revision=document.revision,
            details=details or {},
        )
        for document in documents
    )


def lock_document(document_id, allowed_statuses):
    try:
        document = Document.objects.select_for_update().get(pk=document_id)
    except Document.DoesNotExist as exc:
        raise NotFound("Document not found.") from exc
    if document.status in (Document.Status.DELETED, Document.Status.DELETING):
        raise NotFound("Document not found.")
    if document.status not in allowed_statuses:
        raise DocumentUnavailable()
    if document.operations.filter(
        status__in=(DocumentOperation.Status.PENDING, DocumentOperation.Status.RUNNING)
    ).exists():
        raise DocumentBusy()
    return document


def dispatch_operation(operation_id):
    from documents.tasks import process_document_operation

    try:
        process_document_operation.delay(operation_id)
    except Exception as e:
        make_log("error", f"Document operation dispatch failed: {operation_id}: {e}", exc_info=True)
        with transaction.atomic():
            operation = DocumentOperation.objects.select_for_update().filter(pk=operation_id).first()
            if operation and operation.status == DocumentOperation.Status.PENDING:
                operation.safe_error = "Task dispatch failed; the scheduled redispatch will retry it."
                operation.save(update_fields=("safe_error",))
                audit(
                    operation.document, actor=operation.requester, operation=operation,
                    action=DocumentAuditLog.Action.DISPATCH, outcome=DocumentAuditLog.Outcome.FAILED,
                    details={"error": operation.safe_error},
                )


def accept_upload(*, user, staged, title, description, idempotency_key, document_id=None):
    action = DocumentAuditLog.Action.CREATE if document_id is None else DocumentAuditLog.Action.REPLACE
    fingerprint = hashlib.sha256(json.dumps({
        "action": action,
        "document_id": document_id,
        "title": title,
        "description": description,
        "filename": staged["filename"],
        "content_type": staged["content_type"],
        "size": staged["size"],
        "sha256": staged["checksum"],
    }, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    try:
        with transaction.atomic():
            record, replay = reserve_idempotency_response(
                user=user, key=idempotency_key, fingerprint=fingerprint
            )
            if replay is not None:
                result = (replay["body"], replay["status"])
            else:
                if document_id is None:
                    document = Document.objects.create(title=title, description=description, uploader=user)
                    kind = DocumentOperation.Kind.CREATE
                else:
                    document = lock_document(document_id, (Document.Status.READY,))
                    title = document.title if title is None else title
                    description = document.description if description is None else description
                    kind = DocumentOperation.Kind.REPLACE

                operation = DocumentOperation.objects.create(
                    document=document,
                    requester=user,
                    kind=kind,
                    base_revision=document.revision,
                    proposed_title=title,
                    proposed_description=description,
                    staging_path=staged["path"],
                    destination_key=f"documents/{uuid.uuid4().hex}",
                    obsolete_key=document.object_key if kind == DocumentOperation.Kind.REPLACE else "",
                    original_filename=staged["filename"],
                    content_type=staged["content_type"],
                    size=staged["size"],
                    checksum=staged["checksum"],
                )
                audit(
                    document, actor=user, operation=operation,
                    action=action, outcome=DocumentAuditLog.Outcome.ACCEPTED,
                )
                result = (
                    {"document_id": document.pk, "operation_id": operation.pk, "status": operation.status},
                    202,
                )
                store_idempotency_response(record, body=result[0], status_code=result[1])
                transaction.on_commit(lambda op_id=operation.pk: dispatch_operation(op_id), robust=True)
    except Exception:
        remove_staged_file(staged["path"])
        raise
    if replay is not None:
        remove_staged_file(staged["path"])
    return result


def update_metadata(*, user, document_id, values):
    with transaction.atomic():
        document = lock_document(document_id, (Document.Status.READY,))
        for field in ("title", "description"):
            if field in values:
                setattr(document, field, values[field])
        document.modified_by = user
        document.revision += 1
        document.save()
        audit(
            document, actor=user,
            action=DocumentAuditLog.Action.METADATA_UPDATE, outcome=DocumentAuditLog.Outcome.SUCCEEDED,
        )
    publish_document_event("document.updated", document.pk)
    return document


def accept_delete(*, user, document_id):
    with transaction.atomic():
        document = lock_document(
            document_id,
            (Document.Status.PENDING, Document.Status.READY, Document.Status.FAILED),
        )
        operation = DocumentOperation.objects.create(
            document=document,
            requester=user,
            kind=DocumentOperation.Kind.DELETE,
            base_revision=document.revision,
        )
        document.status = Document.Status.DELETING
        document.revision += 1
        document.save(update_fields=("status", "revision", "updated_at"))
        audit(
            document, actor=user, operation=operation,
            action=DocumentAuditLog.Action.DELETE, outcome=DocumentAuditLog.Outcome.ACCEPTED,
        )
        transaction.on_commit(lambda op_id=operation.pk: dispatch_operation(op_id), robust=True)
    return {"document_id": document.pk, "operation_id": operation.pk, "status": operation.status}, 202


def operation_is_current(operation, document):
    latest_id = document.operations.order_by("-id").values_list("pk", flat=True).first()
    if document.deleted_at is not None or latest_id != operation.pk:
        return False
    expected_status = {
        DocumentOperation.Kind.CREATE: Document.Status.PENDING,
        DocumentOperation.Kind.REPLACE: Document.Status.READY,
        DocumentOperation.Kind.DELETE: Document.Status.DELETING,
    }[operation.kind]
    if document.status != expected_status:
        return False
    if operation.kind == DocumentOperation.Kind.CREATE:
        return not document.object_key
    return document.revision == operation.base_revision


def finish_operation(operation, document):
    if operation.kind == DocumentOperation.Kind.DELETE:
        document.status = Document.Status.DELETED
        document.deleted_at = timezone.now()
        document.title = f"Deleted document {document.pk}"
        document.description = ""
        document.modified_by = None
        document.object_key = ""
        document.original_filename = ""
        document.content_type = ""
        document.size = 0
        document.checksum = ""
        document.save(update_fields=(
            "status", "deleted_at", "title", "description", "modified_by", "object_key", "original_filename",
            "content_type", "size", "checksum", "updated_at",
        ))
    else:
        document.title = operation.proposed_title
        document.description = operation.proposed_description
        document.modified_by = operation.requester
        document.object_key = operation.destination_key
        document.original_filename = operation.original_filename
        document.content_type = operation.content_type
        document.size = operation.size
        document.checksum = operation.checksum
        document.status = Document.Status.READY
        document.revision += 1
        document.save()

    operation.status = DocumentOperation.Status.SUCCEEDED
    operation.safe_error = ""
    operation.completed_at = timezone.now()
    operation.save(update_fields=("status", "safe_error", "completed_at"))
    audit(
        document, actor=operation.requester, operation=operation,
        action=operation.kind, outcome=DocumentAuditLog.Outcome.SUCCEEDED,
    )
    if operation.kind == DocumentOperation.Kind.DELETE:
        return document, None
    event = "document.created" if operation.kind == DocumentOperation.Kind.CREATE else "document.updated"
    return document, event
