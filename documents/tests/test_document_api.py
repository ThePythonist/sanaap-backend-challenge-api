from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from rest_framework.test import APIClient

from documents.models import Document, DocumentAuditLog, DocumentOperation
from documents.tests.helpers import png_bytes
from users.permissions import ADMIN, EDITOR, VIEWER


class DocumentApiTests(TestCase):
    def setUp(self):
        self.admin = self.make_user("doc-admin", ADMIN)
        self.editor = self.make_user("doc-editor", EDITOR)
        self.viewer = self.make_user("doc-viewer", VIEWER)
        self.client = APIClient()

    def make_user(self, username, role):
        user = get_user_model().objects.create_user(username=username, password="Strong-password-872!")
        user.groups.add(Group.objects.get(name=role))
        return user

    def upload(self, name="file.png", content=None, key="upload-1"):
        self.client.force_authenticate(self.editor)
        return self.client.post(
            "/api/v1/documents/",
            {"title": "Manual", "description": "Guide", "file": SimpleUploadedFile(name, content or png_bytes(), "image/png")},
            format="multipart",
            HTTP_IDEMPOTENCY_KEY=key,
        )

    def test_busy_document_cannot_be_deleted(self):
        document = Document.objects.create(title="Pending", uploader=self.editor)
        DocumentOperation.objects.create(
            document=document, requester=self.editor, kind=DocumentOperation.Kind.CREATE,
        )
        self.client.force_authenticate(self.admin)
        response = self.client.delete(f"/api/v1/documents/?document_id={document.pk}")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(DocumentOperation.objects.count(), 1)

    @patch("documents.views.signed_download_url", return_value="https://files.test/signed")
    def test_document_action_matrix(self, signed_url):
        no_role = get_user_model().objects.create_user(username="matrix-no-role")
        conflicting = self.make_user("matrix-conflicting", VIEWER)
        conflicting.groups.add(Group.objects.get(name=EDITOR))
        superuser = get_user_model().objects.create_superuser(username="matrix-root")
        principals = (
            (self.admin, True, True, True),
            (self.editor, True, True, False),
            (self.viewer, True, False, False),
            (superuser, True, True, True),
            (no_role, False, False, False),
            (conflicting, False, False, False),
            (None, False, False, False),
        )
        actions = ("list", "detail", "download", "upload", "metadata", "replace", "delete", "audit")
        for user, can_read, can_edit, can_administer in principals:
            self.client.force_authenticate(user)
            for action in actions:
                with self.subTest(user=user.username if user else "anonymous", action=action):
                    document = Document.objects.create(
                        title="Matrix", uploader=self.editor, status=Document.Status.READY,
                        object_key="documents/matrix", original_filename="matrix.png", content_type="image/png",
                    )
                    url = f"/api/v1/documents/?document_id={document.pk}"
                    operations_before = DocumentOperation.objects.count()
                    if action == "list":
                        response = self.client.get("/api/v1/documents/")
                    elif action == "detail":
                        response = self.client.get(url)
                    elif action == "download":
                        response = self.client.get(f"/api/v1/documents/download/?document_id={document.pk}")
                    elif action == "audit":
                        response = self.client.get(f"/api/v1/documents/audit/?document_id={document.pk}")
                    elif action == "delete":
                        response = self.client.delete(url)
                    elif action == "metadata":
                        response = self.client.patch(url, {"title": "Changed"}, format="json")
                    else:
                        payload = {"file": SimpleUploadedFile("matrix.png", png_bytes(), "image/png")}
                        if action == "upload":
                            payload["title"] = "Uploaded"
                            response = self.client.post(
                                "/api/v1/documents/", payload, format="multipart",
                                HTTP_IDEMPOTENCY_KEY=f"matrix-upload-{document.pk}",
                            )
                        else:
                            response = self.client.patch(
                                url, payload, format="multipart",
                                HTTP_IDEMPOTENCY_KEY=f"matrix-replace-{document.pk}",
                            )
                    allowed = (
                        can_administer if action in ("delete", "audit")
                        else can_edit if action in ("upload", "metadata", "replace")
                        else can_read
                    )
                    expected = 202 if action in ("upload", "replace", "delete") else 200
                    if not allowed:
                        expected = 403 if user else 401
                    self.assertEqual(response.status_code, expected, getattr(response, "data", None))
                    if not allowed:
                        self.assertEqual(DocumentOperation.objects.count(), operations_before)
                        document.refresh_from_db()
                        self.assertEqual((document.title, document.status), ("Matrix", Document.Status.READY))

    @patch("documents.views.signed_download_url", return_value="https://files.test/signed")
    def test_editor_metadata_update_and_viewer_download_authorization(self, signed_url):
        document = Document.objects.create(title="Original", uploader=self.editor, status=Document.Status.READY,
                                           object_key="documents/a", original_filename="report.pdf", content_type="application/pdf")
        self.client.force_authenticate(self.editor)
        response = self.client.patch(f"/api/v1/documents/?document_id={document.pk}", {"title": "Revised"}, format="json")
        self.assertEqual(response.status_code, 200)
        document.refresh_from_db()
        self.assertEqual((document.title, document.revision), ("Revised", 1))
        self.client.force_authenticate(self.viewer)
        operation = DocumentOperation.objects.create(
            document=document, requester=self.editor, kind=DocumentOperation.Kind.REPLACE,
            proposed_title="New revision", status=DocumentOperation.Status.PENDING,
        )
        pending = self.client.get(f"/api/v1/documents/?document_id={document.pk}")
        self.assertEqual((pending.data["status"], pending.data["operation_status"]), (Document.Status.READY, "pending"))
        operation.status = DocumentOperation.Status.RUNNING
        operation.save(update_fields=("status",))
        running = self.client.get(f"/api/v1/documents/?document_id={document.pk}")
        self.assertEqual(running.data["operation_status"], "running")
        self.assertEqual(self.client.get(f"/api/v1/documents/download/?document_id={document.pk}").status_code, 200)
        self.assertEqual(signed_url.call_count, 1)
        self.assertTrue(DocumentAuditLog.objects.filter(action="download_authorized").exists())

    @patch("documents.tasks.process_document_operation.delay")
    def test_competing_mutation_is_rejected(self, dispatch):
        document = Document.objects.create(title="Ready", uploader=self.editor, status=Document.Status.READY,
                                           object_key="documents/a", original_filename="a.png", content_type="image/png")
        DocumentOperation.objects.create(document=document, requester=self.editor, kind=DocumentOperation.Kind.REPLACE,
                                         status=DocumentOperation.Status.PENDING)
        self.client.force_authenticate(self.editor)
        response = self.client.patch(f"/api/v1/documents/?document_id={document.pk}", {"title": "Busy"}, format="json")
        self.assertEqual(response.status_code, 409)

    def test_listing_audits_only_documents_returned_on_the_page(self):
        self.client.force_authenticate(self.viewer)
        for i in range(3):
            Document.objects.create(title=f"Page {i}", uploader=self.editor)
        response = self.client.get("/api/v1/documents/?page_size=2")
        self.assertEqual(response.status_code, 200)
        returned = {item["id"] for item in response.data["results"]}
        events = DocumentAuditLog.objects.filter(action="metadata_read")
        self.assertEqual(set(events.values_list("document_id_snapshot", flat=True)), returned)
        self.assertEqual(events.count(), 2)
        self.assertEqual(set(events.values_list("actor_id", flat=True)), {self.viewer.pk})

    def test_empty_page_and_denied_list_do_not_record_access(self):
        no_role = get_user_model().objects.create_user(username="doc-no-role")
        conflicting = self.make_user("doc-conflicting", VIEWER)
        conflicting.groups.add(Group.objects.get(name=EDITOR))
        anonymous = APIClient()
        self.assertEqual(anonymous.get("/api/v1/documents/").status_code, 401)
        self.client.force_authenticate(self.viewer)
        self.assertEqual(self.client.get("/api/v1/documents/?title=missing").data["results"], [])
        self.assertEqual(DocumentAuditLog.objects.filter(action="metadata_read").count(), 0)
        self.client.force_authenticate(no_role)
        self.assertEqual(self.client.get("/api/v1/documents/").status_code, 403)
        self.client.force_authenticate(conflicting)
        self.assertEqual(self.client.get("/api/v1/documents/").status_code, 403)
        self.assertEqual(DocumentAuditLog.objects.filter(action="metadata_read").count(), 0)

    def test_deleted_document_is_denied_for_metadata_and_download(self):
        document = Document.objects.create(title="Available", uploader=self.editor, status=Document.Status.READY)
        self.client.force_authenticate(self.viewer)
        self.assertEqual(self.client.get(f"/api/v1/documents/?document_id={document.pk}").status_code, 200)
        document.status = Document.Status.DELETED
        document.deleted_at = document.created_at
        document.save(update_fields=("status", "deleted_at"))
        self.assertEqual(self.client.get(f"/api/v1/documents/?document_id={document.pk}").status_code, 404)
        self.assertEqual(self.client.get(f"/api/v1/documents/download/?document_id={document.pk}").status_code, 404)

    def test_upload_schema_has_binary_file_and_key_header_and_keeps_user_routes(self):
        from drf_spectacular.generators import SchemaGenerator

        schema = SchemaGenerator().get_schema(request=None, public=True)
        post = schema["paths"]["/api/v1/documents/"]["post"]
        header = next(item for item in post["parameters"] if item["name"] == "Idempotency-Key")
        self.assertTrue(header["required"])
        request_name = post["requestBody"]["content"]["multipart/form-data"]["schema"]["$ref"].split("/")[-1]
        upload_schema = schema["components"]["schemas"][request_name]
        self.assertEqual(upload_schema["properties"]["file"]["format"], "binary")
        patch = schema["paths"]["/api/v1/documents/"]["patch"]
        patch_header = next(item for item in patch["parameters"] if item["name"] == "Idempotency-Key")
        self.assertFalse(patch_header.get("required", False))
        self.assertTrue(any("users" in path for path in schema["paths"]))
        self.assertTrue(any("auth" in path for path in schema["paths"]))
