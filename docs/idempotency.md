# Idempotent document uploads

`common/idempotency.py` provides two functions used by document uploads and
replacements:

- `reserve_idempotency_response(user, key, fingerprint)` creates or locks the
  user's `IdempotencyRecord`. It returns the stored response body and status for
  a matching completed request, raises `409` for a different request or one still
  in progress, and resets the record once it has expired.
- `store_idempotency_response(record, body, status_code)` saves the response in
  the same transaction as the operation it describes.

Clients send a unique `Idempotency-Key` header per intended action and reuse it
when retrying that action. Records expire after 24 hours, and Celery Beat removes
expired records daily at 03:00. See [dms.md](dms.md) for how the upload
fingerprint is built.
