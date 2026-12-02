# Repository Guidelines

## Project Structure & Module Organization

`config/` contains Django settings, root URLs, pagination, ASGI/WSGI, and Celery configuration. App code belongs in `authentication/` (JWT auth) and `main/` (profile/API features). Shared utilities, models, and Celery tasks live in `common/`. Keep schema changes in each app’s `migrations/`; tests are organized in app-level `tests.py` files. `static/` holds source assets, and `docs/` contains setup notes. Docker Compose, the Dockerfile, and `nginx.conf` define the container stack.

## Build, Test, and Development Commands

Copy `.env.example` to `.env`, then set `SECRET_KEY`, `DB_PASSWORD`, and any environment-specific values. Docker Compose is the standard local setup because the app expects the `db` and `redis` services:

```powershell
docker compose up --build -d
docker compose exec web python manage.py test
docker compose logs -f web celery celery-beat
```

Compose runs migrations and collects static files during startup. Check Django configuration with `docker compose exec web python manage.py check`. To use MinIO, add a valid `minio.license`, enable `USE_OBJECT_STORAGE=True` in `.env`, set MinIO credentials, and start with `docker compose --profile object-storage up --build -d`.

## Coding Style & Naming Conventions

Use four spaces for Python indentation, `snake_case` for modules/functions/variables, and `CapWords` for classes. Follow existing Django patterns: keep views, serializers, and URLs in their app; place reusable cross-app code in `common/`. Create and commit migrations with model changes. No formatter or linter is configured.

## Testing Guidelines

Use Django’s built-in test runner. Add tests beside the app they cover in `main/tests.py` or `authentication/tests.py`; name test methods `test_<behavior>`. Run `python manage.py test` inside the web container. Test files are currently placeholders, and no coverage threshold is configured.

## Commit & Pull Request Guidelines

Git history does not establish a commit format. Use a short imperative subject, such as `Add profile pagination`. Pull requests should describe behavior and configuration changes, mention migrations, and list checks run. Include screenshots only for user-facing UI changes.

## Security & Configuration

Never commit `.env` or `minio.license`. Keep secrets out of settings and source; update `.env.example` when adding required environment variables. Avoid `docker compose down -v` when you need to preserve database, media, or MinIO data.
