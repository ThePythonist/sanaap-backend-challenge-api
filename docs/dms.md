# Document management

## Access and endpoints

All endpoints require an active user JWT and exactly one DMS role. Each view
declares a per-method `required_roles` map that is enforced by the shared
`HasRole` permission:

| Action | Admin | Editor | Viewer |
| --- | --- | --- | --- |
| List/retrieve metadata and request downloads | Yes | Yes | Yes |
| Upload/replace file or update metadata | Yes | Yes | No |
| Delete documents | Yes | No | No |
| Read audit history | Yes | No | No |

- `POST /api/v1/documents/` accepts multipart `title`, optional `description`,
  and `file`. It requires `Idempotency-Key` and returns `202` with the document
  and operation IDs.
- `GET /api/v1/documents/` lists metadata in ID order with pagination (10 by
  default, 50 maximum). Optional filters: `title`, `uploader_id`, `content_type`,
  `status`, `created_from`, and `created_to`.
- `GET /api/v1/documents/?document_id=12` retrieves one document plus the status
  of its latest operation.
- `PATCH /api/v1/documents/?document_id=12` updates `title` and/or `description`
  immediately. Including `file` starts an asynchronous replacement, which requires
  `Idempotency-Key` and returns `202`.
- `DELETE /api/v1/documents/?document_id=12` starts an admin-only asynchronous
  deletion and returns `202`.
- `GET /api/v1/documents/download/?document_id=12` returns a private signed URL
  that is valid for 60 seconds.
- `GET /api/v1/documents/audit/?document_id=12` returns the paginated, admin-only
  audit history.

Error codes: `400` invalid input, `401` missing or invalid authentication, `403`
role not allowed, `404` missing or deleted document, `409` busy or unavailable
document or idempotency conflict, `413` file too large, `415` unsupported request
content type.

## Validation and storage

The brief asks for image uploads; PDF is accepted as well. Supported types are
JPEG, PNG, WebP, and PDF, up to 10 MiB. The file extension, declared content type,
and actual bytes must agree. Images must open and decode with Pillow, whose
decompression-bomb guard also applies. PDFs must start with a PDF header, parse,
and not be encrypted. Validation does not scan for malware.

The upload is streamed to the shared `document_staging` volume while its size is
counted and its SHA-256 calculated. Nginx rejects bodies over 11 MiB before they
reach Django. Celery receives only an operation ID and uploads the staged file to
the private `DOCUMENT_BUCKET` under a key chosen in advance. Downloads go through
signed URLs created for `DOCUMENT_SIGNING_ENDPOINT_URL`. Anyone holding a URL can
use it until it expires, and a role change does not revoke URLs already issued.

## Lifecycle

Each change that touches storage is a `DocumentOperation`. A document can have
only one active (`pending` or `running`) operation, which is enforced by a
database constraint and by locking the document row.

1. **Accept.** The API locks the document, checks its state, records the
   operation with the document's current `base_revision`, writes an audit event,
   and dispatches the Celery task after the transaction commits.
2. **Claim.** The worker locks the document and operation and confirms the
   operation is still current. That means it is the latest operation, the
   document is in the expected status, and the document revision still equals
   `base_revision`. If not, the operation fails without touching storage.
3. **Storage work.** Create and replace upload the staged file. Delete removes the
   document's current object, every object key recorded by its operations, and
   every staged file. Database locks are not held during storage I/O.
4. **Finalize.** Under locks, the worker checks again that the operation is
   current, then publishes the new state. Replacements keep the old file live
   until this commit. Deletes leave a minimal `deleted` record.
5. **Clean up.** Staged files and replaced objects are removed on a best-effort
   basis. A cleanup failure is logged and never undoes a published result.

Every step can safely run more than once: re-uploading to the same key and
deleting objects that are already gone are both harmless. Recovery therefore
needs no operator tooling:

- Celery retries a failed attempt up to two more times with backoff.
- Celery Beat runs `redispatch_stale_operations` every five minutes. It
  re-dispatches operations left `pending` for over five minutes (for example after
  a broker outage), and resets operations `running` for over 15 minutes back to
  `pending` (for example after a worker crash).
- When retries run out, the operation is marked `failed` and its staged file and
  uploaded object are discarded. A failed initial upload marks the document
  `failed`. The client uploads again to recover.

## Idempotency, caching, and events

Uploads and replacements require a user-scoped `Idempotency-Key`. The fingerprint
covers the action, target document, metadata, filename, detected content type,
size, and checksum, so multipart boundaries do not matter. A matching retry
replays the stored acceptance response. A changed request with the same key
returns `409`. Keys expire after 24 hours.

Redis caches each user's effective role (`user:role:<id>`), because every
permission check on every request needs it. A signal clears the entry whenever
the user's groups change, so role changes take effect immediately. If Redis is
unavailable, the role is read from the database. Document data and signed URLs
are not cached.

`document.created` and `document.updated` WebSocket events are published only
after the change commits. They are best-effort: clients should refresh state
after reconnecting.

## Audit log

Audit events record metadata reads (only for documents actually returned),
metadata updates, download authorizations, acceptance, retries, success, and
failure of operations. They exclude file contents, credentials, tokens, and signed
URLs. The audit log is never used to control the workflow. Audit history and the
deleted document record are kept.

## Verification

Run `docker compose exec web python manage.py test`. Ordinary tests use in-memory
cache and channel layers. The opt-in integration checks described in the README
exercise real MinIO, Celery, and Redis.
