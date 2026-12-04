import os
import asyncio
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from urllib.parse import urlsplit, urlunsplit
from pathlib import Path
from unittest import skipUnless

import requests
from channels_redis.core import RedisChannelLayer
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.test import TransactionTestCase, override_settings, tag
from PIL import Image
from io import BytesIO
from rest_framework.test import APIClient

from config.celery import app
from documents.models import DocumentOperation
from documents.services import accept_delete, accept_upload
from documents.tests.helpers import png_bytes
from documents.utils import delete_object, remove_staged_file, signed_download_url, stage_upload
from notifications.services import DOCUMENT_NOTIFICATIONS_GROUP


@tag("document_integration")
@skipUnless(os.environ.get("RUN_DOCUMENT_WORKFLOW_INTEGRATION_TESTS") == "1",
            "Set RUN_DOCUMENT_WORKFLOW_INTEGRATION_TESTS=1 with PostgreSQL, Redis, MinIO, and an isolated worker queue.")
class DocumentWorkflowIntegrationTests(TransactionTestCase):
    reset_sequences = True

    def wait_for_status(self, operation_id, expected):
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            try:
                operation = DocumentOperation.objects.get(pk=operation_id)
            except DocumentOperation.DoesNotExist:
                time.sleep(0.2)
                continue
            if operation.status == expected:
                return operation
            if operation.status == DocumentOperation.Status.FAILED:
                self.fail(f"Worker failed operation {operation_id}: {operation.safe_error}")
            time.sleep(0.2)
        self.fail(f"Timed out waiting for operation {operation_id} to become {expected}.")

    def wait_for_worker(self, worker_name, process):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if process.poll() is not None:
                self.fail("The isolated Celery worker exited before becoming ready.")
            if app.control.ping(timeout=0.5, destination=[worker_name]):
                return
            time.sleep(0.25)
        self.fail("The isolated Celery worker did not answer the readiness check.")

    @override_settings(DOCUMENT_SIGNING_ENDPOINT_URL="http://minio:9000")
    def test_real_worker_upload_download_replace_delete_and_anonymous_denial(self):
        queue = f"dms-smoke-{uuid.uuid4().hex}"
        worker_name = f"{queue}@{socket.gethostname()}"
        previous_queue = app.conf.task_default_queue
        app.conf.task_default_queue = queue
        env = os.environ.copy()
        env.update({
            "DB_NAME": str(connection.settings_dict["NAME"]),
            "DB_USER": str(connection.settings_dict["USER"]),
            "DB_PASSWORD": str(connection.settings_dict["PASSWORD"]),
            "DB_HOST": str(connection.settings_dict["HOST"]),
            "DB_PORT": str(connection.settings_dict["PORT"]),
            "CELERY_BROKER_URL": os.environ.get("CELERY_BROKER_URL", "redis://redis:6379/0"),
            "DOCUMENT_SIGNING_ENDPOINT_URL": "http://minio:9000",
            "PYTHONPATH": str(Path(__file__).resolve().parents[2]),
            "DMS_TEST_CHANNEL_PREFIX": queue,
        })
        layer = RedisChannelLayer(
            hosts=[env.get("CHANNEL_REDIS_URL", "redis://redis:6379/2")], prefix=queue,
        )
        loop = asyncio.new_event_loop()
        channel = loop.run_until_complete(layer.new_channel())
        loop.run_until_complete(layer.group_add(DOCUMENT_NOTIFICATIONS_GROUP, channel))
        worker_args = [
            "worker", "--pool=solo", "--concurrency=1", "--queues", queue,
            "--hostname", worker_name, "--loglevel=WARNING", "--without-gossip", "--without-mingle",
        ]
        worker_code = (
            "import os; from django.conf import settings; "
            "settings.CHANNEL_LAYERS={'default': {'BACKEND': 'channels_redis.core.RedisChannelLayer', "
            "'CONFIG': {'hosts': [os.environ.get('CHANNEL_REDIS_URL', 'redis://redis:6379/2')], "
            "'prefix': os.environ['DMS_TEST_CHANNEL_PREFIX']}}}; "
            f"from config.celery import app; app.worker_main({worker_args!r})"
        )
        with tempfile.TemporaryDirectory(prefix="dms-worker-") as worker_dir:
            worker = subprocess.Popen(
                [sys.executable, "-c", worker_code],
                cwd=worker_dir, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            object_keys = []
            staging_paths = []
            try:
                self.wait_for_worker(worker_name, worker)
                user = get_user_model().objects.create_user(username=f"dms-smoke-{uuid.uuid4().hex}")
                initial = stage_upload(
                    SimpleUploadedFile("initial.png", png_bytes(), content_type="image/png"),
                    declared_type="image/png",
                )
                staging_paths.append(initial["path"])
                accepted, _ = accept_upload(
                    user=user, staged=initial, title="Integration document", description="",
                    idempotency_key=uuid.uuid4().hex,
                )
                object_keys.append(DocumentOperation.objects.get(pk=accepted["operation_id"]).destination_key)
                created = self.wait_for_status(accepted["operation_id"], DocumentOperation.Status.SUCCEEDED)
                event = loop.run_until_complete(asyncio.wait_for(layer.receive(channel), timeout=10))
                self.assertEqual(event["payload"]["event"], "document.created")
                self.assertEqual(event["payload"]["document_id"], created.document_id)

                document = created.document
                anonymous = APIClient()
                self.assertEqual(anonymous.get(f"/api/v1/documents/?document_id={document.pk}").status_code, 401)
                signed_url = signed_download_url(document)
                response = requests.get(signed_url, timeout=10)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.content, png_bytes())
                parsed = urlsplit(signed_url)
                unsigned_url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
                self.assertEqual(requests.get(unsigned_url, timeout=10).status_code, 403)

                encoded = BytesIO()
                Image.new("RGB", (2, 2), "orange").save(encoded, format="PNG")
                replacement = stage_upload(
                    SimpleUploadedFile("replacement.png", encoded.getvalue(), content_type="image/png"),
                    declared_type="image/png",
                )
                staging_paths.append(replacement["path"])
                replaced_response, _ = accept_upload(
                    user=user, staged=replacement, title=None, description=None,
                    idempotency_key=uuid.uuid4().hex, document_id=document.pk,
                )
                object_keys.append(
                    DocumentOperation.objects.get(pk=replaced_response["operation_id"]).destination_key
                )
                replaced = self.wait_for_status(replaced_response["operation_id"], DocumentOperation.Status.SUCCEEDED)
                event = loop.run_until_complete(asyncio.wait_for(layer.receive(channel), timeout=10))
                self.assertEqual(event["payload"]["event"], "document.updated")
                self.assertEqual(event["payload"]["document_id"], replaced.document_id)
                response = requests.get(signed_download_url(replaced.document), timeout=10)
                self.assertEqual(response.content, encoded.getvalue())

                deletion, _ = accept_delete(user=user, document_id=document.pk)
                deleted = self.wait_for_status(deletion["operation_id"], DocumentOperation.Status.SUCCEEDED)
                self.assertEqual(deleted.document.status, "deleted")
                self.assertEqual(requests.get(signed_url, timeout=10).status_code, 404)
            finally:
                if worker.poll() is None:
                    worker.terminate()
                    try:
                        worker.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        worker.kill()
                        worker.wait(timeout=5)
                app.conf.task_default_queue = previous_queue
                loop.run_until_complete(layer.group_discard(DOCUMENT_NOTIFICATIONS_GROUP, channel))
                loop.run_until_complete(layer.close_pools())
                loop.close()
                for key in object_keys:
                    try:
                        delete_object(key)
                    except Exception:
                        pass
                for path in staging_paths:
                    try:
                        remove_staged_file(path)
                    except Exception:
                        pass
