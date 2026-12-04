import json
from datetime import timedelta

from django.utils import timezone

from common.exceptions import IdempotencyConflict
from common.models import IdempotencyRecord

IDEMPOTENCY_KEY_TTL = timedelta(hours=24)


def reserve_idempotency_response(*, user, key, fingerprint, now=None):
    """Lock the key for this user and return its record plus any stored response."""
    now = now or timezone.now()
    record, created = IdempotencyRecord.objects.get_or_create(
        user=user,
        key=key,
        defaults={"request_fingerprint": fingerprint, "expires_at": now + IDEMPOTENCY_KEY_TTL},
    )
    if created:
        return record, None

    record = IdempotencyRecord.objects.select_for_update().get(pk=record.pk)
    if record.expires_at <= now:
        record.request_fingerprint = fingerprint
        record.response_status = None
        record.response_body = None
        record.created_at = now
        record.expires_at = now + IDEMPOTENCY_KEY_TTL
        record.save(update_fields=(
            "request_fingerprint", "response_status", "response_body", "created_at", "expires_at",
        ))
        return record, None
    if record.request_fingerprint != fingerprint:
        raise IdempotencyConflict()
    if record.response_status is None or record.response_body is None:
        raise IdempotencyConflict("A matching request is still being processed. Retry shortly.")
    return record, {"body": json.loads(record.response_body), "status": record.response_status}


def store_idempotency_response(record, *, body, status_code):
    record.response_status = status_code
    record.response_body = json.dumps(body)
    record.save(update_fields=("response_status", "response_body"))
