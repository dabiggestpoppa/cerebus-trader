# Container deployment (§12, §13)

Status: **delivered, not executed.** No container runtime is installed on this
host, so no image was built and no compose service was started. Nothing below is
reported as tested.

## Image

`Dockerfile`:

* `python:3.11-slim` base, non-root user `cerebus` (uid 10001);
* `curl` installed only for the health check;
* `app/`, `scripts/` and `configs/` copied; **the canonical corpus is not
  copied**;
* `HEALTHCHECK` calls `GET /forge/v1/application/readiness` and fails on a
  non-2xx answer;
* no secret, no token and no default operator in any layer.

The corpus stays out of the image on purpose: proprietary research must not be in
a distributable artifact. The private-staging compose mounts it read-only.

## Private-staging compose

`docker-compose.private-staging.yml`, name `cerebus-private-staging`:

| Service | Design |
|---|---|
| `postgres` | `postgres:16-alpine`, named volume, health check, **no published port** |
| `migrate` | one-shot, `profiles: ["migrations"]`, runs the explicit migration CLI, `restart: "no"`, read-only root |
| `app` | built image, `127.0.0.1:${CEREBUS_PORT}:8000`, `PRIVATE_STAGING`, read-only corpus mount, named data and log volumes, `read_only: true` with a `/tmp` tmpfs, health check, `restart: unless-stopped` |

Properties that matter:

* the database is reachable only on the internal network;
* the application publishes on loopback only, so it is not exposed to the LAN;
* migrations never run from application startup — they are a separate, explicit
  service that is never started by `up`;
* secrets come from `.env.private-staging`, which is git-ignored;
* `no-new-privileges` on both long-running services.

`.env.private-staging.example` documents every variable and holds no working
secret.

The legacy `docker-compose.yml` and `ENVIRONMENT=prod` path are untouched, so the
previous behaviour — no durable login, no profile — is preserved exactly.

## What an operator must do

```bash
cp .env.private-staging.example .env.private-staging   # then fill in real values
docker compose -f docker-compose.private-staging.yml build
docker compose -f docker-compose.private-staging.yml up -d postgres
docker compose -f docker-compose.private-staging.yml --profile migrations run --rm migrate
docker compose -f docker-compose.private-staging.yml up -d app
docker compose -f docker-compose.private-staging.yml exec app \
    python scripts/ba55_provision_operator.py provision \
    --email ops@example.invalid --role RESEARCH_ADMIN --ttl-minutes 480 \
    --token-out /app/data/operator.token
```

The image must contain the pgvector extension for migration 003. `postgres:16-alpine`
does not ship it; the operator must use an image that does, or install the
extension. This is the same named dependency as `POSTGRESQL_LANE.md`.
