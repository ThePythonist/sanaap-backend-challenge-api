from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from documents.models import Document, DocumentOperation
from documents.tasks import redispatch_stale_operations


class StaleOperationRedispatchTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="redispatch-user")

    def make_operation(self, status, age):
        document = Document.objects.create(title="Draft", uploader=self.user)
        operation = DocumentOperation.objects.create(
            document=document, requester=self.user, kind=DocumentOperation.Kind.CREATE, status=status,
        )
        DocumentOperation.objects.filter(pk=operation.pk).update(created_at=timezone.now() - age)
        return operation

    @patch("documents.tasks.process_document_operation.delay")
    def test_only_stale_work_is_redispatched(self, dispatch):
        stale_pending = self.make_operation(DocumentOperation.Status.PENDING, timedelta(minutes=6))
        fresh_pending = self.make_operation(DocumentOperation.Status.PENDING, timedelta(minutes=1))
        stuck_running = self.make_operation(DocumentOperation.Status.RUNNING, timedelta(minutes=16))
        fresh_running = self.make_operation(DocumentOperation.Status.RUNNING, timedelta(minutes=2))

        self.assertEqual(redispatch_stale_operations(), 2)
        self.assertEqual(
            sorted(call.args[0] for call in dispatch.call_args_list),
            sorted([stale_pending.pk, stuck_running.pk]),
        )
        stuck_running.refresh_from_db()
        fresh_pending.refresh_from_db()
        fresh_running.refresh_from_db()
        self.assertEqual(stuck_running.status, DocumentOperation.Status.PENDING)
        self.assertEqual(fresh_pending.status, DocumentOperation.Status.PENDING)
        self.assertEqual(fresh_running.status, DocumentOperation.Status.RUNNING)
