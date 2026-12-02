# Deployment Guide

## Scope

This Compose setup is for a single Linux host. It runs Django/Gunicorn, PostgreSQL, Redis, Celery worker/Beat, and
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

## Data, updates, and object storage

Compose stores PostgreSQL data in `postgres_data` and local uploads in `media_data`. Back them up regularly and keep
backups off the host. A normal `docker compose down` preserves named volumes; `docker compose down -v` deletes them.
Before deploying changes that include migrations, take a database backup, then run `docker compose up --build -d`.

`USE_OBJECT_STORAGE=False` keeps uploads on the local media volume. For production object storage, configure a
production S3-compatible service and its credentials. The optional MinIO AIStor Free profile in this repository is
documented for development/testing and requires a license; do not use that profile as production storage.
See [object-storage.md](object-storage.md) for its setup and switching behavior.
