from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

from django.contrib.auth import get_user_model
from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase, override_settings, skipUnlessDBFeature
from rest_framework.test import APIClient

from common.idempotency import reserve_idempotency_response
from common.models import IdempotencyRecord
from documents.models import Document, DocumentOperation
from documents.tests.helpers import png_bytes
from django.contrib.auth.models import Group


def multipart(boundary, *, title, filename, content):
    body = bytearray()
    body.extend(f'--{boundary}\r\nContent-Disposition: form-data; name="title"\r\n\r\n{title}\r\n'.encode())
    body.extend(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        'Content-Type: image/png\r\n\r\n'.encode()
    )
    body.extend(content)
    body.extend(f'\r\n--{boundary}--\r\n'.encode())
    return bytes(body)


class MultipartIdempotencyTests(TestCase):
    @patch("documents.tasks.process_document_operation.delay")
    def test_same_file_replays_across_multipart_boundaries(self, dispatch):
        user = get_user_model().objects.create_user(username="multipart-editor")
        user.groups.add(Group.objects.get(name="editor"))
        client = APIClient()
        client.force_authenticate(user)
        responses = []
        for boundary in ("first-boundary", "different-boundary"):
            with self.captureOnCommitCallbacks(execute=True):
                responses.append(client.generic(
                    "POST", "/api/v1/documents/",
                    data=multipart(boundary, title="One", filename="one.png", content=png_bytes()),
                    content_type=f"multipart/form-data; boundary={boundary}",
                    HTTP_IDEMPOTENCY_KEY="same-action",
                ))
        self.assertEqual(responses[0].status_code, 202)
        self.assertEqual(responses[0].data, responses[1].data)
        self.assertEqual(DocumentOperation.objects.count(), 1)
        self.assertEqual(dispatch.call_count, 1)
        conflict = client.generic(
            "POST", "/api/v1/documents/",
            data=multipart("third-boundary", title="One", filename="one.png", content=png_bytes((3, 3))),
            content_type="multipart/form-data; boundary=third-boundary",
            HTTP_IDEMPOTENCY_KEY="same-action",
        )
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(DocumentOperation.objects.count(), 1)


class ConcurrentMultipartIdempotencyTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_simultaneous_uploads_accept_one_document_and_replay_one_response(self):
        user = get_user_model().objects.create_user(username="concurrent-multipart")
        group, _ = Group.objects.get_or_create(name="editor")
        user.groups.add(group)
        barrier = Barrier(2)

        def reserve_together(**kwargs):
            barrier.wait(timeout=10)
            return reserve_idempotency_response(**kwargs)

        def upload(boundary):
            close_old_connections()
            try:
                client = APIClient()
                client.force_authenticate(get_user_model().objects.get(pk=user.pk))
                response = client.generic(
                    "POST", "/api/v1/documents/",
                    data=multipart(boundary, title="Concurrent", filename="one.png", content=png_bytes()),
                    content_type=f"multipart/form-data; boundary={boundary}",
                    HTTP_IDEMPOTENCY_KEY="concurrent-action",
                )
                return response.status_code, response.data
            finally:
                close_old_connections()

        with TemporaryDirectory() as directory, override_settings(DOCUMENT_STAGING_DIR=directory):
            with patch("documents.services.reserve_idempotency_response", side_effect=reserve_together), \
                 patch("documents.tasks.process_document_operation.delay") as dispatch:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    responses = list(pool.map(upload, ("first-concurrent", "second-concurrent")))
            self.assertEqual([code for code, _ in responses], [202, 202])
            self.assertEqual(responses[0][1], responses[1][1])
            self.assertEqual(Document.objects.count(), 1)
            self.assertEqual(DocumentOperation.objects.count(), 1)
            self.assertEqual(IdempotencyRecord.objects.count(), 1)
            self.assertEqual(dispatch.call_count, 1)
            self.assertEqual(len(list(Path(directory).glob("*.upload"))), 1)
