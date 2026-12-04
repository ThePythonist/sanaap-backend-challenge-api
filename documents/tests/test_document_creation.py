from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from documents.models import DocumentOperation
from documents.services import accept_upload, audit as real_audit


class DocumentCreationTests(TestCase):
    def test_post_commit_dispatch_and_dispatch_audit_failures_preserve_committed_input(self):
        user = get_user_model().objects.create_user(username="dispatch-failure")
        with TemporaryDirectory() as directory, override_settings(DOCUMENT_STAGING_DIR=directory):
            staged_path = Path(directory) / "accepted.upload"
            staged_path.write_bytes(b"accepted bytes")
            staged = {
                "path": str(staged_path), "filename": "accepted.pdf", "content_type": "application/pdf",
                "size": staged_path.stat().st_size, "checksum": "a" * 64,
            }

            def audit_with_dispatch_failure(documents, **kwargs):
                if kwargs["action"] == "dispatch":
                    raise RuntimeError("audit storage unavailable")
                return real_audit(documents, **kwargs)

            with patch("documents.tasks.process_document_operation.delay", side_effect=OSError("broker down")):
                with patch("documents.services.audit", side_effect=audit_with_dispatch_failure):
                    with self.captureOnCommitCallbacks(execute=True):
                        payload, status_code = accept_upload(
                            user=user, staged=staged, title="Accepted", description="",
                            idempotency_key="dispatch-failure-key",
                        )
            self.assertEqual(status_code, 202)
            operation = DocumentOperation.objects.get(pk=payload["operation_id"])
            self.assertEqual(operation.status, DocumentOperation.Status.PENDING)
            self.assertTrue(staged_path.exists())

            replay_path = Path(directory) / "replay.upload"
            replay_path.write_bytes(b"accepted bytes")
            replay_staged = {**staged, "path": str(replay_path)}
            replay_payload, replay_status = accept_upload(
                user=user, staged=replay_staged, title="Accepted", description="",
                idempotency_key="dispatch-failure-key",
            )
            self.assertEqual((replay_payload, replay_status), (payload, status_code))
            self.assertFalse(replay_path.exists())
            self.assertEqual(DocumentOperation.objects.count(), 1)
