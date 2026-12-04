# Deployment Guide

## Scope

This Compose setup is for a single Linux host. It runs Django/Daphne, PostgreSQL, Redis, Celery worker/Beat, and
Nginx. It is not a highly available or fully hardened production platform yet.

## Prepare the server

Install Docker Engine and the Compose plugin, point your domain to the host, and allow inbound SSH, HTTP, and HTTPS in
the firewall. Clone the repository and create `.env` from `.env.example`. Set a strong, unique `SECRET_KEY` and
`DB_PASSWORD`; set `DEBUG=False`, `ALLOWED_HOSTS` to the hostnames only, and `CSRF_TRUSTED_ORIGINS` to full HTTPS
origins. Never commit `.env`.

Before public use, set `CORS_ALLOWED_ORIGINS` in `.env` to the frontend origin (comma-separated if there is more than
one). Leave it empty when the frontend and API share an origin. `nginx.conf` currently listens only on port 80 and uses
a catch-all server name. Configure your domain and HTTPS at Nginx or a trusted TLS proxy, then enable Django’s
secure-cookie and trusted-proxy settings. The current cookie settings are not secure for HTTPS deployments.

## Start and verify

```sh
docker compose config --quiet
docker compose up --build -d
docker compose ps
docker compose logs -f web celery celery-beat nginx
```

Nginx publishes port 80; the database and Redis are available only inside the Compose network. On startup, the `migrate`
service applies migrations and runs `collectstatic`. After configuring HTTPS and the domain, run
`docker compose exec web python manage.py check --deploy` and address the deployment warnings before exposing the
service publicly.

Daphne serves `config.asgi:application` for both HTTP and WebSockets on internal
port 8000. Nginx forwards `/ws/` upgrades and serves static files as before. The web
service waits for migrations to complete and Redis to become healthy. Set
`WEBSOCKET_ALLOWED_ORIGINS` to the frontend page origins (including scheme and any
non-default port); empty configuration denies WebSocket access. Enable HTTPS at
the public proxy and use `wss://` in production. Gunicorn-specific environment
variables are no longer used.

Configure `CACHE_URL` and `CHANNEL_REDIS_URL` for Redis databases 1 and 2. Celery
continues using database 0. All application services load these settings from
`.env`, with Compose-network defaults in Django. Redis is internal to the Compose
network and must not be exposed publicly. See [websockets.md](websockets.md) for
authentication, notifications, caching boundaries, and separate test commands.

The migration seeds the `admin`, `editor`, and `viewer` role groups without
changing existing memberships. The existing Django superuser acts as the initial
application administrator; no role backfill is required. After migrations apply,
use the existing JWT login endpoint and the user management API to create
ordinary accounts and assign roles. See [rbac.md](rbac.md) for endpoint details
and role policy.

After rebuilding, run `docker compose exec web python manage.py check`,
`docker compose exec nginx nginx -t`, and the documented tests. Confirm that the
login endpoint still responds through Nginx and that a valid WebSocket client
receives the authentication confirmation through `/ws/notifications/`.

## Scale the web service

Run multiple Docker Compose replicas to increase the number of application server
processes. For example, start three web containers:

```sh
docker compose up -d --scale web=3
```

Each replica runs one Daphne process and handles HTTP and WebSocket connections.
Nginx resolves the web replicas through Docker DNS and distributes new connections
between them. The shared Redis channel layer carries notifications to users
connected to any replica. PostgreSQL, Redis, and storage remain shared services.

These replicas run on the same host; this does not provide automatic scaling or
protection against host failure. Keep `--scale web=3` in subsequent `up` commands
when maintaining three replicas, including rebuilds. To return to one replica:

```sh
docker compose up -d --scale web=1
```

An established WebSocket stays on its selected replica. Scaling down or recreating
containers can disconnect clients; clients must reconnect, authenticate, and fetch
the latest document state to recover changes missed while disconnected.

## Data, updates, and object storage

Compose stores PostgreSQL data in `postgres_data`, documents in `minio_data`, and in-flight uploads in
`document_staging`. Back them up regularly and keep backups off the host. A normal `docker compose down` preserves
named volumes; `docker compose down -v` deletes them.
Before deploying changes that include migrations, take a database backup, then run `docker compose up --build -d`.

The document API uses the private `DOCUMENT_BUCKET` (default `documents`) over S3-compatible access. Create that bucket
privately in MinIO/S3, configure its credentials, and set `DOCUMENT_SIGNING_ENDPOINT_URL` to a host API clients
can reach; signed URL hosts cannot be rewritten after signing. The shared `document_staging` volume must remain
available to every web and Celery replica. For production object storage, configure a
production S3-compatible service and its credentials. The optional MinIO AIStor Free profile in this repository is
documented for development/testing and requires a license; do not use that profile as production storage.
See [object-storage.md](object-storage.md) for its setup and switching behavior.
