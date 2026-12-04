from pathlib import Path

from PIL import Image, UnidentifiedImageError
from pypdf import PdfReader
from rest_framework.exceptions import ValidationError

MAX_DOCUMENT_BYTES = 10 * 1024 * 1024
SUPPORTED_TYPES = {
    ".jpg": ("image/jpeg", "JPEG"),
    ".jpeg": ("image/jpeg", "JPEG"),
    ".png": ("image/png", "PNG"),
    ".webp": ("image/webp", "WEBP"),
    ".pdf": ("application/pdf", "PDF"),
}


def validate_staged_file(path, *, filename, declared_type):
    suffix = Path(filename).suffix.lower()
    expected = SUPPORTED_TYPES.get(suffix)
    if expected is None:
        raise ValidationError({"file": "Only JPEG, PNG, WebP, and PDF files are supported."})
    expected_type, kind = expected
    if declared_type and declared_type != expected_type:
        raise ValidationError({"file": "The declared content type does not match the file extension."})

    if kind == "PDF":
        try:
            with open(path, "rb") as source:
                if source.read(5) != b"%PDF-":
                    raise ValidationError({"file": "The file is not a valid PDF."})
                source.seek(0)
                if PdfReader(source, strict=True).is_encrypted:
                    raise ValidationError({"file": "Password-protected PDFs are not supported."})
        except ValidationError:
            raise
        except Exception as exc:
            raise ValidationError({"file": "The PDF is malformed or truncated."}) from exc
        return expected_type

    try:
        with Image.open(path) as image:
            if image.format != kind:
                raise ValidationError({"file": "The image content does not match its extension."})
            image.verify()
        with Image.open(path) as image:
            image.load()
    except ValidationError:
        raise
    except (UnidentifiedImageError, OSError, EOFError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValidationError({"file": "The image is malformed or truncated."}) from exc
    return expected_type
