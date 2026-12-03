import hashlib
import json
from datetime import timedelta
from functools import wraps
from common.models import IdempotencyRecord
from django.db import transaction
from django.utils import timezone
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.exceptions import (
    APIException,
    NotAcceptable,
    NotAuthenticated,
    UnsupportedMediaType,
    ValidationError,
)

IDEMPOTENCY_KEY_HEADER = "Idempotency-Key"
IDEMPOTENCY_KEY_TTL = timedelta(hours=24)
MAX_REQUEST_BODY_BYTES = 1024 * 1024
SUPPORTED_METHODS = {"POST", "PUT", "PATCH"}
REPLAYABLE_RESPONSE_HEADERS = {"location", "etag", "last-modified"}


class IdempotencyConflict(APIException):
    status_code = 409
    default_detail = "This idempotency key was already used for a different request."
    default_code = "idempotency_conflict"


class IdempotencyPayloadTooLarge(APIException):
    status_code = 413
    default_detail = "Idempotent request bodies must be 1 MiB or smaller."
    default_code = "idempotency_payload_too_large"


def request_fingerprint(request, body):
    components = (
        request.method.upper().encode(),
        request.get_full_path().encode(),
        (request.content_type or "").encode(),
        body,
    )
    return hashlib.sha256(b"\0".join(components)).hexdigest()


def response_headers(response):
    return {
        name.lower(): response[name]
        for name in REPLAYABLE_RESPONSE_HEADERS
        if name in response
    }


def idempotent(view_method):
    @wraps(view_method)
    def wrapped(view, request, *args, **kwargs):
        method = request.method.upper()
        if method not in SUPPORTED_METHODS:
            raise RuntimeError(
                f"@idempotent can only decorate {', '.join(sorted(SUPPORTED_METHODS))} handlers."
            )

        if not getattr(request.user, "is_authenticated", False):
            raise NotAuthenticated("Idempotent endpoints require an authenticated user.")

        if not isinstance(getattr(request, "accepted_renderer", None), JSONRenderer):
            raise NotAcceptable("Idempotent endpoints support JSON responses only.")

        key = request.headers.get(IDEMPOTENCY_KEY_HEADER, "").strip()
        if not key:
            raise ValidationError({IDEMPOTENCY_KEY_HEADER: "This header is required."})
        if len(key) > 255:
            raise ValidationError({IDEMPOTENCY_KEY_HEADER: "Must be 255 characters or fewer."})

        content_length = request.META.get("CONTENT_LENGTH")
        if content_length and content_length.isdigit() and int(content_length) > MAX_REQUEST_BODY_BYTES:
            raise IdempotencyPayloadTooLarge()

        body = request.body
        if body and request.content_type != "application/json":
            raise UnsupportedMediaType(request.content_type or "unknown")
        if len(body) > MAX_REQUEST_BODY_BYTES:
            raise IdempotencyPayloadTooLarge()

        fingerprint = request_fingerprint(request, body)
        now = timezone.now()

        with transaction.atomic():
            record, created = IdempotencyRecord.objects.get_or_create(
                user=request.user,
                key=key,
                defaults={
                    "request_fingerprint": fingerprint,
                    "expires_at": now + IDEMPOTENCY_KEY_TTL,
                },
            )

            if not created:
                record = IdempotencyRecord.objects.select_for_update().get(pk=record.pk)
                if record.expires_at <= now:
                    record.request_fingerprint = fingerprint
                    record.response_status = None
                    record.response_body = None
                    record.response_headers = {}
                    record.created_at = now
                    record.expires_at = now + IDEMPOTENCY_KEY_TTL
                    record.save(
                        update_fields=(
                            "request_fingerprint",
                            "response_status",
                            "response_body",
                            "response_headers",
                            "created_at",
                            "expires_at",
                        )
                    )
                elif record.request_fingerprint != fingerprint:
                    raise IdempotencyConflict()
                else:
                    if record.response_status is None or record.response_body is None:
                        raise IdempotencyConflict(
                            "A matching request is still being processed. Retry shortly."
                        )
                    return Response(
                        json.loads(record.response_body),
                        status=record.response_status,
                        headers=record.response_headers,
                    )

            response = view_method(view, request, *args, **kwargs)
            if not isinstance(response, Response):
                raise TypeError("@idempotent views must return a DRF Response.")

            response_body = JSONRenderer().render(response.data).decode("utf-8")
            record.request_fingerprint = fingerprint
            record.response_status = response.status_code
            record.response_body = response_body
            record.response_headers = response_headers(response)
            record.save(
                update_fields=(
                    "request_fingerprint",
                    "response_status",
                    "response_body",
                    "response_headers",
                )
            )
            return response

    return wrapped
