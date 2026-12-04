import hashlib
import uuid
from pathlib import Path

import boto3
from botocore.config import Config
from django.conf import settings
from rest_framework.exceptions import ValidationError

from common.exceptions import DocumentTooLarge
from documents.validators import MAX_DOCUMENT_BYTES, validate_staged_file


def idempotency_key(request):
    key = request.headers.get("Idempotency-Key", "").strip()
    if not key or len(key) > 255:
        raise ValidationError({"Idempotency-Key": "A key of 1 to 255 characters is required."})
    return key


def stage_upload(upload, *, declared_type):
    root = Path(settings.DOCUMENT_STAGING_DIR)
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{uuid.uuid4().hex}.upload"
    filename = Path(upload.name.replace("\\", "/")).name
    filename = filename.replace('"', "").replace("\r", "").replace("\n", "")
    if not filename or len(filename) > 255:
        raise ValidationError({"file": "Filename must be between 1 and 255 characters."})
    digest = hashlib.sha256()
    size = 0
    try:
        with open(path, "xb") as destination:
            for chunk in upload.chunks():
                size += len(chunk)
                if size > MAX_DOCUMENT_BYTES:
                    raise DocumentTooLarge()
                digest.update(chunk)
                destination.write(chunk)
        content_type = validate_staged_file(path, filename=upload.name, declared_type=declared_type)
        return {
            "path": str(path),
            "size": size,
            "checksum": digest.hexdigest(),
            "content_type": content_type,
            "filename": filename,
        }
    except Exception:
        path.unlink(missing_ok=True)
        raise


def safe_staging_path(value):
    root = Path(settings.DOCUMENT_STAGING_DIR).resolve()
    path = Path(value).resolve()
    if not path.is_relative_to(root):
        raise ValueError("Staging reference is outside the configured staging directory.")
    return path


def remove_staged_file(value):
    if not value:
        return
    safe_staging_path(value).unlink(missing_ok=True)


def storage_client(*, signing=False):
    endpoint = settings.DOCUMENT_SIGNING_ENDPOINT_URL if signing else settings.DOCUMENT_STORAGE_ENDPOINT_URL
    return boto3.client(
        "s3",
        endpoint_url=endpoint or None,
        aws_access_key_id=settings.DOCUMENT_STORAGE_ACCESS_KEY_ID,
        aws_secret_access_key=settings.DOCUMENT_STORAGE_SECRET_ACCESS_KEY,
        region_name=settings.DOCUMENT_STORAGE_REGION,
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": settings.DOCUMENT_STORAGE_ADDRESSING_STYLE},
        ),
    )


def upload_staged_object(operation):
    path = safe_staging_path(operation.staging_path)
    with open(path, "rb") as source:
        storage_client().put_object(
            Bucket=settings.DOCUMENT_BUCKET,
            Key=operation.destination_key,
            Body=source,
            ContentType=operation.content_type,
            Metadata={"sha256": operation.checksum},
        )


def delete_object(key):
    if key:
        storage_client().delete_object(Bucket=settings.DOCUMENT_BUCKET, Key=key)


def signed_download_url(document):
    return storage_client(signing=True).generate_presigned_url(
        "get_object",
        Params={
            "Bucket": settings.DOCUMENT_BUCKET,
            "Key": document.object_key,
            "ResponseContentDisposition": f'attachment; filename="{document.original_filename}"',
            "ResponseContentType": document.content_type,
        },
        ExpiresIn=60,
    )
