from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from PIL import Image
from pypdf import PdfWriter
from rest_framework.exceptions import ValidationError

from common.exceptions import DocumentTooLarge
from documents.tests.helpers import png_bytes
from documents.utils import stage_upload
from documents.validators import MAX_DOCUMENT_BYTES, validate_staged_file


class DocumentValidationTests(SimpleTestCase):
    def test_valid_image_is_staged_and_hashed(self):
        with TemporaryDirectory() as directory, override_settings(DOCUMENT_STAGING_DIR=directory):
            upload = SimpleUploadedFile("photo.png", png_bytes(), content_type="image/png")
            staged = stage_upload(upload, declared_type=upload.content_type)
            self.assertEqual(staged["size"], len(png_bytes()))
            self.assertEqual(staged["content_type"], "image/png")
            self.assertTrue(Path(staged["path"]).is_file())

    def test_unsupported_mislabeled_and_truncated_files_are_rejected(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "file.png"
            path.write_bytes(b"not an image")
            with self.assertRaises(ValidationError):
                validate_staged_file(path, filename="file.png", declared_type="image/png")
            path.write_bytes(png_bytes())
            with self.assertRaises(ValidationError):
                validate_staged_file(path, filename="file.png", declared_type="image/jpeg")
            with self.assertRaises(ValidationError):
                validate_staged_file(path, filename="file.gif", declared_type="image/gif")

    def test_truncated_jpeg_fails_full_decode_and_staging_is_removed(self):
        with TemporaryDirectory() as directory, override_settings(DOCUMENT_STAGING_DIR=directory):
            encoded = BytesIO()
            Image.new("RGB", (40, 40), "navy").save(encoded, format="JPEG")
            truncated = encoded.getvalue()[:-50]
            upload = SimpleUploadedFile("truncated.jpg", truncated, content_type="image/jpeg")
            with self.assertRaises(ValidationError):
                stage_upload(upload, declared_type="image/jpeg")
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_password_protected_and_truncated_pdfs_are_rejected(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "file.pdf"
            writer = PdfWriter()
            writer.add_blank_page(width=72, height=72)
            writer.encrypt("secret")
            with path.open("wb") as target:
                writer.write(target)
            with self.assertRaises(ValidationError):
                validate_staged_file(path, filename="file.pdf", declared_type="application/pdf")
            path.write_bytes(b"%PDF-1.7\ntruncated")
            with self.assertRaises(ValidationError):
                validate_staged_file(path, filename="file.pdf", declared_type="application/pdf")

    def test_oversized_upload_is_removed_from_staging(self):
        class Chunks:
            name = "large.png"
            content_type = "image/png"

            def chunks(self):
                yield b"x" * (MAX_DOCUMENT_BYTES + 1)

        with TemporaryDirectory() as directory, override_settings(DOCUMENT_STAGING_DIR=directory):
            with self.assertRaises(DocumentTooLarge):
                stage_upload(Chunks(), declared_type="image/png")
            self.assertEqual(list(Path(directory).iterdir()), [])
