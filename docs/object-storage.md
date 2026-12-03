# Object storage

The default file storage is local. Set `USE_OBJECT_STORAGE=True` to use the S3-compatible backend instead. Static files stay on the existing Nginx/WhiteNoise setup.

## Local MinIO

MinIO AIStor Free is for development and testing on a single node. Its current license agreement limits use to 10 TiB and non-commercial development/testing. It does not include at-rest encryption. Do not use this local setup for production or sensitive files. See the [AIStor Free agreement](https://www.min.io/legal/aistor-free-agreement).

1. Obtain an AIStor Free license and save it as `minio.license` beside `docker-compose.yml`. The file is ignored by Git and excluded from the Docker build.
2. Set `MINIO_ROOT_USER` and `MINIO_ROOT_PASSWORD` in `.env`. For this local sample, Django uses these credentials unless `OBJECT_STORAGE_ACCESS_KEY_ID` and `OBJECT_STORAGE_SECRET_ACCESS_KEY` are set.
3. Set `USE_OBJECT_STORAGE=True` in `.env`.
4. Start the stack with `docker compose up --build -d`. MinIO is part of the default stack.
5. Open `http://localhost:9001`, sign in with the MinIO credentials, and create the bucket named by `OBJECT_STORAGE_BUCKET` (default `media`).

Django and Celery connect to MinIO at `http://minio:9000` inside the Compose network. The console and S3 API ports are bound to localhost on the host. MinIO stores objects in the `minio_data` volume; keep that volume when recreating containers.

## Switching storage

`USE_OBJECT_STORAGE` selects one backend for the whole application. Changing it does not move files. Existing database rows continue to hold the file key, so switching backends without copying the objects can make existing files unavailable. Keep one backend per environment, or migrate and verify all objects before switching.

When connecting to Amazon S3 or another S3-compatible service, set `OBJECT_STORAGE_ENDPOINT_URL` to that service's endpoint and supply its bucket, region, and credentials. Leave the endpoint blank for AWS S3. Files exposed as URLs to browsers may need a public endpoint configuration; `http://minio:9000` is only resolvable inside Docker.
