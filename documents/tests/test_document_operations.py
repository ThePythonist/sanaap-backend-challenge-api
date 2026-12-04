from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase, TransactionTestCase

from documents.models import Document, DocumentAuditLog, DocumentOperation
from documents.tasks import process_document_operation
from users.permissions import EDITOR


class DocumentOperationTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="operation-editor")
        self.user.groups.add(Group.objects.get(name=EDITOR))

    @patch("documents.tasks.publish_document_event")
    @patch("documents.tasks.upload_staged_object")
    def test_create_operation_publishes_once_and_duplicate_delivery_is_safe(self, upload, publish):
        document = Document.objects.create(title="Draft", uploader=self.user)
        operation = DocumentOperation.objects.create(
            document=document, requester=self.user, kind=DocumentOperation.Kind.CREATE,
            proposed_title="Published", destination_key="documents/final", original_filename="report.pdf",
            content_type="application/pdf", size=17, checksum="a" * 64,
        )
        self.assertEqual(process_document_operation.run(operation.pk), DocumentOperation.Status.SUCCEEDED)
        document.refresh_from_db()
        operation.refresh_from_db()
        self.assertEqual((document.status, document.revision, document.object_key),
                         (Document.Status.READY, 1, "documents/final"))
        self.assertEqual(operation.status, DocumentOperation.Status.SUCCEEDED)
        self.assertEqual(DocumentAuditLog.objects.filter(operation=operation, outcome="succeeded").count(), 1)
        self.assertEqual(process_document_operation.run(operation.pk), DocumentOperation.Status.SUCCEEDED)
        self.assertEqual(upload.call_count, 1)
        self.assertEqual(publish.call_count, 1)

    @patch("documents.tasks.upload_staged_object", side_effect=OSError("storage down"))
    def test_failed_replacement_preserves_published_document(self, upload):
        document = Document.objects.create(title="Current", uploader=self.user, status=Document.Status.READY,
                                           object_key="documents/current", original_filename="current.png",
                                           content_type="image/png", size=12, checksum="b" * 64, revision=2)
        operation = DocumentOperation.objects.create(
            document=document, requester=self.user, kind=DocumentOperation.Kind.REPLACE, base_revision=2,
            proposed_title="Replacement", staging_path="", destination_key="documents/new",
            obsolete_key="documents/current", original_filename="new.png", content_type="image/png",
            size=18, checksum="c" * 64,
        )
        with self.assertRaises(OSError):
            process_document_operation.run(operation.pk)
        document.refresh_from_db()
        operation.refresh_from_db()
        self.assertEqual((document.status, document.title, document.object_key),
                         (Document.Status.READY, "Current", "documents/current"))
        self.assertEqual(operation.status, DocumentOperation.Status.PENDING)
        self.assertEqual(upload.call_count, 1)

    @patch("documents.tasks.delete_object", side_effect=OSError("MinIO unavailable"))
    @patch("documents.tasks.upload_staged_object")
    def test_published_replacement_survives_obsolete_cleanup_failure(self, upload, delete):
        document = Document.objects.create(title="Current", uploader=self.user, status=Document.Status.READY,
                                           object_key="documents/current", revision=2)
        operation = DocumentOperation.objects.create(
            document=document, requester=self.user, kind=DocumentOperation.Kind.REPLACE, base_revision=2,
            proposed_title="New", destination_key="documents/new", obsolete_key="documents/current",
            original_filename="new.png", content_type="image/png", size=5, checksum="a" * 64,
        )
        self.assertEqual(process_document_operation.run(operation.pk), DocumentOperation.Status.SUCCEEDED)
        document.refresh_from_db()
        operation.refresh_from_db()
        self.assertEqual(document.object_key, "documents/new")
        self.assertEqual(operation.obsolete_key, "documents/current")
        self.assertEqual(delete.call_count, 1)

    @patch("documents.tasks.delete_object")
    @patch("documents.tasks.upload_staged_object")
    def test_stale_replacement_is_terminal_without_upload_or_state_change(self, upload, delete):
        document = Document.objects.create(title="Newer", uploader=self.user, status=Document.Status.READY,
                                           object_key="documents/current", revision=8)
        operation = DocumentOperation.objects.create(
            document=document, requester=self.user, kind=DocumentOperation.Kind.REPLACE, base_revision=7,
            proposed_title="Obsolete", destination_key="documents/old-retry",
        )
        self.assertEqual(process_document_operation.run(operation.pk), DocumentOperation.Status.FAILED)
        document.refresh_from_db()
        self.assertEqual((document.title, document.object_key, document.revision),
                         ("Newer", "documents/current", 8))
        upload.assert_not_called()

    @patch("documents.tasks.delete_object")
    @patch("documents.tasks.upload_staged_object")
    def test_obsolete_create_does_not_change_the_document_lifecycle(self, upload, delete):
        document = Document.objects.create(title="Pending", uploader=self.user)
        operation = DocumentOperation.objects.create(
            document=document, requester=self.user, kind=DocumentOperation.Kind.CREATE,
            destination_key="documents/old-create",
        )
        DocumentOperation.objects.create(
            document=document, requester=self.user, kind=DocumentOperation.Kind.CREATE,
            status=DocumentOperation.Status.SUCCEEDED, destination_key="documents/new-create",
        )
        self.assertEqual(process_document_operation.run(operation.pk), DocumentOperation.Status.FAILED)
        document.refresh_from_db()
        self.assertEqual((document.status, document.revision), (Document.Status.PENDING, 0))
        upload.assert_not_called()

    @patch("documents.tasks.delete_object")
    @patch("documents.tasks.process_document_operation.retry")
    @patch("documents.tasks.upload_staged_object", side_effect=OSError("persistent storage failure"))
    def test_retry_exhaustion_is_terminal_and_audited(self, upload, retry, delete):
        document = Document.objects.create(title="Draft", uploader=self.user)
        operation = DocumentOperation.objects.create(
            document=document, requester=self.user, kind=DocumentOperation.Kind.CREATE,
            destination_key="documents/exhausted",
        )
        process_document_operation.push_request(retries=2)
        try:
            self.assertEqual(process_document_operation.run(operation.pk), DocumentOperation.Status.FAILED)
        finally:
            process_document_operation.pop_request()
        operation.refresh_from_db()
        document.refresh_from_db()
        self.assertTrue(DocumentAuditLog.objects.filter(operation=operation, action="create", outcome="failed").exists())
        self.assertEqual(document.status, Document.Status.FAILED)
        retry.assert_not_called()

    @patch("notifications.services.async_to_sync", side_effect=OSError("Redis down"))
    @patch("documents.tasks.upload_staged_object")
    def test_notification_failure_does_not_repeat_successful_document_effects(self, upload, publish):
        document = Document.objects.create(title="Draft", uploader=self.user)
        operation = DocumentOperation.objects.create(
            document=document, requester=self.user, kind=DocumentOperation.Kind.CREATE,
            proposed_title="Published", destination_key="documents/published",
        )
        with self.assertLogs(level="ERROR") as captured:
            self.assertEqual(process_document_operation.run(operation.pk), DocumentOperation.Status.SUCCEEDED)
        self.assertIn("Redis down", captured.records[0].getMessage())
        self.assertIn("Traceback (most recent call last)", captured.output[0])
        self.assertEqual(process_document_operation.run(operation.pk), DocumentOperation.Status.SUCCEEDED)
        self.assertEqual(upload.call_count, 1)

    @patch("documents.tasks.finish_operation", side_effect=OSError("database finalization failed"))
    @patch("documents.tasks.upload_staged_object")
    def test_finalization_failure_retains_pending_work_after_storage_write(self, upload, finish):
        document = Document.objects.create(title="Draft", uploader=self.user)
        operation = DocumentOperation.objects.create(
            document=document, requester=self.user, kind=DocumentOperation.Kind.CREATE,
            proposed_title="Published", destination_key="documents/published",
        )
        with self.assertRaises(OSError):
            process_document_operation.run(operation.pk)
        operation.refresh_from_db()
        document.refresh_from_db()
        self.assertEqual(operation.status, DocumentOperation.Status.PENDING)
        self.assertEqual(document.status, Document.Status.PENDING)
        self.assertEqual(upload.call_count, 1)
        finish.assert_called_once()

    @patch("documents.tasks.remove_staged_file")
    @patch("documents.tasks.delete_object")
    def test_failed_delete_retries_then_removes_every_managed_object(self, delete, remove_stage):
        def fail_once(key):
            if delete.call_count == 1:
                raise OSError("temporary storage failure")

        delete.side_effect = fail_once
        document = Document.objects.create(title="Delete me", uploader=self.user, status=Document.Status.READY,
                                           object_key="documents/current", revision=3)
        DocumentOperation.objects.create(
            document=document, requester=self.user, kind=DocumentOperation.Kind.CREATE,
            status=DocumentOperation.Status.SUCCEEDED, destination_key="documents/current",
        )
        DocumentOperation.objects.create(
            document=document, requester=self.user, kind=DocumentOperation.Kind.REPLACE,
            status=DocumentOperation.Status.FAILED, destination_key="documents/orphan",
            obsolete_key="documents/older", staging_path="C:/test/stage.upload",
        )
        document.status = Document.Status.DELETING
        document.revision += 1
        document.save(update_fields=("status", "revision", "updated_at"))
        operation = DocumentOperation.objects.create(
            document=document, requester=self.user, kind=DocumentOperation.Kind.DELETE,
            base_revision=document.revision,
        )
        with self.assertRaises(OSError):
            process_document_operation.run(operation.pk)
        document.refresh_from_db()
        operation.refresh_from_db()
        self.assertEqual(document.status, Document.Status.DELETING)
        self.assertEqual(operation.status, DocumentOperation.Status.PENDING)

        self.assertEqual(process_document_operation.run(operation.pk), DocumentOperation.Status.SUCCEEDED)
        document.refresh_from_db()
        self.assertEqual(document.status, Document.Status.DELETED)
        self.assertEqual(document.object_key, "")
        self.assertGreaterEqual(delete.call_count, 3)
        remove_stage.assert_called_once()


class DocumentTaskConcurrencyTests(TransactionTestCase):
    @patch("documents.tasks.publish_document_event")
    @patch("documents.tasks.upload_staged_object")
    def test_duplicate_delivery_cannot_claim_the_same_operation_twice(self, upload, publish):
        user = get_user_model().objects.create_user(username="concurrent-worker")
        document = Document.objects.create(title="Concurrent", uploader=user)
        operation = DocumentOperation.objects.create(
            document=document, requester=user, kind=DocumentOperation.Kind.CREATE,
            destination_key="documents/concurrent", original_filename="a.png",
            content_type="image/png", size=12, checksum="d" * 64,
        )
        barrier = Barrier(2)

        def deliver():
            barrier.wait()
            return process_document_operation.run(operation.pk)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: deliver(), range(2)))
        operation.refresh_from_db()
        self.assertEqual(operation.status, DocumentOperation.Status.SUCCEEDED)
        self.assertEqual(upload.call_count, 1)
        self.assertIn(DocumentOperation.Status.SUCCEEDED, results)
        self.assertTrue(set(results).issubset({DocumentOperation.Status.RUNNING, DocumentOperation.Status.SUCCEEDED}))
