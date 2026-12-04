import os
import uuid
from types import SimpleNamespace

import requests
from django.conf import settings
from django.test import override_settings
from django.test import SimpleTestCase, tag

from documents.utils import delete_object, signed_download_url, storage_client


@tag("document_integration")
class MinioIntegrationTests(SimpleTestCase):
    @override_settings(DOCUMENT_SIGNING_ENDPOINT_URL="http://minio:9000")
    def test_private_object_can_be_uploaded_and_downloaded_through_a_signed_url(self):
        if os.environ.get("RUN_DOCUMENT_INTEGRATION_TESTS") != "1":
            self.skipTest("Set RUN_DOCUMENT_INTEGRATION_TESTS=1 against a private MinIO bucket.")
        key = f"integration-tests/{uuid.uuid4().hex}.txt"
        client = storage_client()
        try:
            client.put_object(Bucket=settings.DOCUMENT_BUCKET, Key=key, Body=b"integration check", ContentType="text/plain")
            self.assertTrue(client.head_object(Bucket=settings.DOCUMENT_BUCKET, Key=key)["ContentLength"] > 0)
            url = signed_download_url(SimpleNamespace(
                object_key=key, original_filename="integration.txt", content_type="text/plain"
            ))
            self.assertIn("X-Amz-Signature", url)
            response = requests.get(url, timeout=5)
            self.assertEqual(response.content, b"integration check")
        finally:
            delete_object(key)
