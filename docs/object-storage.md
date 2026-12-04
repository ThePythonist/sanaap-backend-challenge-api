# Object storage

Documents are stored in a private S3-compatible bucket (MinIO in the Compose stack). Static files stay on the existing Nginx/WhiteNoise setup.

## Local MinIO

MinIO AIStor Free is for development and testing on a single node. Its current license agreement limits use to 10 TiB and non-commercial development/testing. It does not include at-rest encryption. Do not use this local setup for production or sensitive files. See the [AIStor Free agreement](https://www.min.io/legal/aistor-free-agreement).

1. Obtain an AIStor Free license and save it as `minio.license` beside `docker-compose.yml`. The file is ignored by Git and excluded from the Docker build.
2. Set `MINIO_ROOT_USER` and `MINIO_ROOT_PASSWORD` in `.env`. For this local sample, Django uses these credentials unless `OBJECT_STORAGE_ACCESS_KEY_ID` and `OBJECT_STORAGE_SECRET_ACCESS_KEY` are set.
3. Start the stack with `docker compose up --build -d`. MinIO is part of the default stack.
4. Open `http://localhost:9001`, sign in with the MinIO credentials, and create the private bucket named by `DOCUMENT_BUCKET` (default `documents`).

Django and Celery connect to MinIO at `http://minio:9000` inside the Compose network. The console and S3 API ports are bound to localhost on the host. MinIO stores objects in the `minio_data` volume; keep that volume when recreating containers.

## Other S3 services

When connecting to Amazon S3 or another S3-compatible service, set `OBJECT_STORAGE_ENDPOINT_URL` to that service's endpoint and supply its bucket, region, and credentials. Leave the endpoint blank for AWS S3. `http://minio:9000` is only resolvable inside Docker, so signed URLs use `DOCUMENT_SIGNING_ENDPOINT_URL`.

## Private documents

The document API uses `DOCUMENT_BUCKET` (default `documents`) and
keeps it private. Create the bucket explicitly and do not enable anonymous/public
access. It uses `OBJECT_STORAGE_ENDPOINT_URL`, credentials, region, and addressing
style for worker operations. Set `DOCUMENT_SIGNING_ENDPOINT_URL` to the same S3
service through a hostname reachable by API clients; the hostname is part of the
signature and must not be rewritten after signing. The Compose `document_staging`
volume is shared by the web and Celery containers and must persist while work is
pending or being retried.
