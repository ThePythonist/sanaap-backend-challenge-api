# sanaap-backend-challenge-api

Django 5.2 and Django REST Framework API with JWT authentication, user roles,
private document storage, asynchronous document processing, and WebSocket event
broadcasts.

## Run locally

Copy `.env.example` to `.env`, set the database and Django secrets plus MinIO
credentials, obtain a MinIO AIStor license as `minio.license`, and configure a
private bucket named by `DOCUMENT_BUCKET` (default `documents`). Set
`DOCUMENT_SIGNING_ENDPOINT_URL` to an address the API clients can reach. Then:

```sh
docker compose up --build -d
docker compose exec web python manage.py check
docker compose exec web python manage.py test
```

Compose applies migrations, starts PostgreSQL and Redis, and runs the web and
Celery services. The `document_staging` volume is shared by web and workers.
See [deployment](docs/deployment.md), [DMS API and operations](docs/dms.md),
and [object storage](docs/object-storage.md).

## Document API

All document endpoints require JWT authentication and one of the seeded DMS
roles. Admins and editors can upload or update; admins alone can delete and read
audit history; all three roles can read metadata and request signed downloads.
Uploads accept images (JPEG, PNG, WebP) and, beyond the brief, PDF, up to 10 MiB.
They are processed asynchronously by Celery; Celery retries and a periodic Beat
redispatch provide recovery without operator commands. User roles are cached in
Redis and login is rate limited. See [docs/dms.md](docs/dms.md) for the
lifecycle, failure handling, and known storage and notification boundaries.

## Checks

The opt-in MinIO integration test writes and removes one uniquely named object:

```sh
docker compose exec -e RUN_DOCUMENT_INTEGRATION_TESTS=1 web python manage.py test --tag=document_integration
```

For the full PostgreSQL/Celery/MinIO/Redis workflow, including signed download,
replacement, deletion, anonymous API/storage denial, and creation/update events,
run the isolated worker check:

```sh
docker compose exec -e RUN_DOCUMENT_WORKFLOW_INTEGRATION_TESTS=1 web python manage.py test documents.tests.test_document_workflow_integration
```

Both checks are opt-in and use unique object keys. The worker check uses a unique
queue and Redis channel namespace. Ordinary tests use an in-memory cache/channel
layer; opt-in Redis tests explicitly select isolated Redis settings. See
[docs/websockets.md](docs/websockets.md) for the separate Redis integration command.
