from datetime import timedelta

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from common.customlogs import make_log
from common.exceptions import OperationNoLongerApplicable
from documents.models import Document, DocumentAuditLog, DocumentOperation
from documents.services import audit, finish_operation, operation_is_current, publish_document_event
from documents.utils import delete_object, remove_staged_file, upload_staged_object


def lock_document_operation(operation_id):
    document_id = DocumentOperation.objects.filter(pk=operation_id).values_list("document_id", flat=True).first()
    if document_id is None:
        raise DocumentOperation.DoesNotExist
    document = Document.objects.select_for_update().get(pk=document_id)
    operation = DocumentOperation.objects.select_for_update().select_related("requester").get(
        pk=operation_id, document=document
    )
    return document, operation


def discard_files(operation, *fields):
    for field in fields:
        value = getattr(operation, field)
        if not value:
            continue
        remove = remove_staged_file if field == "staging_path" else delete_object
        try:
            remove(value)
        except Exception as e:
            make_log("error", f"Document cleanup failed for operation {operation.pk} ({field}): {e}", exc_info=True)
            continue
        setattr(operation, field, "")
        operation.save(update_fields=(field,))


def cleanup_document_files(document):
    object_keys = set(document.operations.exclude(destination_key="").values_list("destination_key", flat=True))
    object_keys.update(document.operations.exclude(obsolete_key="").values_list("obsolete_key", flat=True))
    if document.object_key:
        object_keys.add(document.object_key)
    for key in sorted(object_keys):
        delete_object(key)

    staging_paths = document.operations.exclude(staging_path="").values_list("staging_path", flat=True)
    for path in sorted(set(staging_paths)):
        remove_staged_file(path)

    if document.object_key:
        document.object_key = ""
        document.save(update_fields=("object_key", "updated_at"))


@shared_task(bind=True, max_retries=2)
def process_document_operation(self, operation_id):
    with transaction.atomic():
        document, operation = lock_document_operation(operation_id)
        if operation.status != DocumentOperation.Status.PENDING:
            return operation.status
        current = operation_is_current(operation, document)
        if current:
            operation.status = DocumentOperation.Status.RUNNING
            operation.safe_error = ""
            operation.save(update_fields=("status", "safe_error"))
        else:
            operation.status = DocumentOperation.Status.FAILED
            operation.safe_error = "Operation no longer applies to the current document state."
            operation.completed_at = timezone.now()
            operation.save(update_fields=("status", "safe_error", "completed_at"))
            audit(
                document, actor=operation.requester, operation=operation,
                action=operation.kind, outcome=DocumentAuditLog.Outcome.FAILED,
                details={"error": operation.safe_error},
            )
    if not current:
        discard_files(operation, "staging_path", "destination_key")
        return DocumentOperation.Status.FAILED

    try:
        if operation.kind == DocumentOperation.Kind.DELETE:
            cleanup_document_files(document)
        else:
            upload_staged_object(operation)

        with transaction.atomic():
            document, locked = lock_document_operation(operation_id)
            if locked.status != DocumentOperation.Status.RUNNING:
                return locked.status
            if not operation_is_current(locked, document):
                raise OperationNoLongerApplicable()
            document, event = finish_operation(locked, document)

        discard_files(locked, "staging_path", "obsolete_key")
        if event:
            publish_document_event(event, document.pk)
        return DocumentOperation.Status.SUCCEEDED
    except Exception as e:
        make_log("error", f"Document operation {operation_id} failed: {e}", exc_info=True)
        retrying = (
            not isinstance(e, OperationNoLongerApplicable)
            and self.request.retries < self.max_retries
        )
        with transaction.atomic():
            document, failed = lock_document_operation(operation_id)
            if failed.status != DocumentOperation.Status.RUNNING:
                return failed.status
            failed.safe_error = (
                "Operation no longer applies to the current document state."
                if isinstance(e, OperationNoLongerApplicable)
                else "Document operation failed; inspect worker logs for details."
            )
            if retrying:
                failed.status = DocumentOperation.Status.PENDING
                failed.save(update_fields=("status", "safe_error"))
                audit(
                    document, actor=failed.requester, operation=failed,
                    action=DocumentAuditLog.Action.RETRY, outcome=DocumentAuditLog.Outcome.SCHEDULED,
                    details={"attempt": self.request.retries + 1},
                )
            else:
                failed.status = DocumentOperation.Status.FAILED
                failed.completed_at = timezone.now()
                failed.save(update_fields=("status", "safe_error", "completed_at"))
                if (
                    failed.kind == DocumentOperation.Kind.CREATE
                    and document.status == Document.Status.PENDING
                    and operation_is_current(failed, document)
                ):
                    document.status = Document.Status.FAILED
                    document.revision += 1
                    document.save(update_fields=("status", "revision", "updated_at"))
                audit(
                    document, actor=failed.requester, operation=failed,
                    action=failed.kind, outcome=DocumentAuditLog.Outcome.FAILED,
                    details={"error": failed.safe_error},
                )
        if retrying:
            raise self.retry(exc=e, countdown=min(300, 30 * (2 ** self.request.retries)))
        discard_files(failed, "staging_path", "destination_key")
        return DocumentOperation.Status.FAILED


@shared_task
def redispatch_stale_operations():
    now = timezone.now()
    stale = set(DocumentOperation.objects.filter(
        status=DocumentOperation.Status.RUNNING,
        created_at__lte=now - timedelta(minutes=15),
    ).values_list("pk", flat=True))
    if stale:
        DocumentOperation.objects.filter(pk__in=stale).update(
            status=DocumentOperation.Status.PENDING,
            safe_error="Requeued after a stale running claim.",
        )
    stale.update(DocumentOperation.objects.filter(
        status=DocumentOperation.Status.PENDING,
        created_at__lte=now - timedelta(minutes=5),
    ).values_list("pk", flat=True))
    for operation_id in sorted(stale):
        process_document_operation.delay(operation_id)
    return len(stale)
