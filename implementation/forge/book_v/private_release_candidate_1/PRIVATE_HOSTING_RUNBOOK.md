# Private hosting runbook — single authorized private server

## Scope

One authorized private server, not exposed to the public internet. Access via an
SSH tunnel or authorized private network only. No external DNS, no domain
purchase, no paid service, no public deployment.

This runbook is a procedure. It does **not** purchase infrastructure, register a
domain, configure external DNS, or modify a remote server. Those are operator
decisions requiring separate authorization.

## Hosting information needed from the operator

| Item | Required value |
|---|---|
| Private server (SSH or private network) | reachable by the operator only |
| Server OS | Ubuntu 22.04 LTS (amd64) — the tested target |
| CPU | 2 vCPU minimum |
| Memory | 4 GiB minimum |
| Storage | 40 GiB minimum (PostgreSQL data + logs + corpus) |
| Docker | Docker Engine + Compose plugin |
| PostgreSQL | 16.x with pgvector extension |
| Canonical corpus | transferred to the server and mounted read-only |
| Secrets | `CEREBUS_DB_PASSWORD`, `CEREBUS_DB_USER`, `CEREBUS_DB_NAME`, operator TTL |

## Supported operating system

Ubuntu 22.04 LTS (amd64). Docker Engine and Compose plugin required.

## Required CPU, memory, storage

* CPU: 2 vCPU minimum
* Memory: 4 GiB minimum
* Storage: 40 GiB minimum (PostgreSQL data directory, application logs, corpus mount)

## Docker and Compose prerequisites

* Docker Engine installed and running.
* Compose plugin available (`docker compose`).
* The operator's user able to run `docker compose` (or via sudo with approval).

## Required PostgreSQL and pgvector versions

* PostgreSQL 16.x (server major version 16).
* pgvector extension installed on the PostgreSQL server (migration 003 requires
  `CREATE EXTENSION vector`).
* The compose file uses `pgvector/pgvector:pg16`.

## Repository checkout

```bash
git clone https://github.com/dabiggestpoppa/cerebus-trader.git
cd cerebus-trader
git checkout forge
# Required starting HEAD fdd5c442b196ab720676820f55759d1c3129c6fb; final SHA per RELEASE_MANIFEST.json
```

## Secret provisioning

Create `.env.private-staging` (git-ignored) on the server:

```
CEREBUS_DB_USER=cerebus
CEREBUS_DB_PASSWORD=<operator-chosen-secret>
CEREBUS_DB_NAME=cerebus
CEREBUS_PORT=8443
CEREBUS_RATE_LIMIT_PER_MINUTE=240
CEREBUS_MAX_BODY_BYTES=1048576
CEREBUS_INFERENCE_MODE=DETERMINISTIC_LOCAL
CEREBUS_PROFILE=PRIVATE_STAGING
FORGE_ENVIRONMENT=staging
```

Never commit `.env.private-staging`. Never put the database URL or operator
token in image layers, logs, readiness responses, CI output, or screenshots.

## Canonical corpus transfer and mounting

Transfer the canonical corpus (`corpus/`) to the server by an authorized private
channel (SSH tunnel / private network). Do not transmit proprietary research to
an unauthorized build environment.

Mount it read-only in compose:

```
- ./corpus:/app/corpus:ro
```

The corpus is **not** baked into the image.

## Migration commands

Run on the server, before starting the app:

```bash
# Status (read-only, no changes)
docker compose -f docker-compose.private-staging.yml --profile migrations run --rm migrate --status

# Apply migrations 001-007 explicitly
docker compose -f docker-compose.private-staging.yml --profile migrations run --rm migrate --apply

# Check compatibility (exit 0 when current)
docker compose -f docker-compose.private-staging.yml --profile migrations run --rm migrate --check
```

Migrations are never applied by application startup.

## Operator provisioning

Provision one operator explicitly (nothing is auto-generated in a private
profile):

```bash
PYTHONPATH=. python scripts/ba55_provision_operator.py --url \
  postgresql+psycopg2://cerebus:<password>@postgres:5432/cerebus \
  provision --email ops@example.invalid --role RESEARCH_ADMIN --ttl-minutes 60 \
  --token-out /tmp/operator.token
```

The raw token is printed/written once; only its SHA-256 digest is persisted.
No default administrative account exists. Session lifetime is bounded
(1–1440 minutes). Revocation is durable (database-backed, survives restart).

## Startup

```bash
docker compose -f docker-compose.private-staging.yml up -d
```

The app binds to `127.0.0.1:8000` inside the container and is published on the
server loopback `127.0.0.1:${CEREBUS_PORT:-8443}`. Access only via SSH tunnel
or authorized private network. Do not open to the public internet.

## Health verification

```bash
curl -fsS http://127.0.0.1:8443/forge/v1/application/readiness
```

Expect HTTP 200 with `"status": "READY"` when all required dependencies
(persistence, authentication, corpus) are ready. The container health check
hits the same endpoint and fails (exit 1) otherwise.

## Browser access

Via SSH tunnel: `ssh -L 8443:127.0.0.1:8443 <user>@<private-server>`, then
open `http://127.0.0.1:8443` locally. Desktop and mobile navigation are the
same HTTP surface; mobile is a viewport consideration, not a separate API.

## Restart

```bash
docker compose -f docker-compose.private-staging.yml restart app
```

Sessions and snapshots are database-backed and survive restart. Revoked
credentials remain invalid after restart.

## Backup

```bash
docker exec <postgres-container> pg_dump -U cerebus -d cerebus > cerebus_backup_$(date +%F).sql
```

## Restoration

```bash
docker exec -i <postgres-container> psql -U cerebus -d cerebus < cerebus_backup_<date>.sql
```

Verify restored generation and snapshot digests match the pre-backup values.

## Rollback

Revert to the previous image tag/commit, re-apply migrations if needed, and
restart. Database schema is forward-only; do not roll back migrations.

## Upgrade procedure

1. Check out the new `forge` commit.
2. Rebuild the image (`docker compose build`).
3. Apply pending migrations explicitly (`migrate --apply`).
4. Restart the app (`docker compose up -d`).
5. Verify readiness and that sessions/snapshots survived.

## Operational log inspection

Application logs are written to `/app/logs` (mounted volume `cerebus-logs`).
PostgreSQL logs are in the postgres container data volume. Inspect via
`docker compose logs app` and `docker compose logs postgres`. Logs must never
contain the database URL, operator token, or raw provider payloads.

## Security posture

* No published PostgreSQL port (internal network only).
* Loopback-only application binding.
* Read-only root filesystem; writable only for data/logs volumes and /tmp.
* Non-root process (`no-new-privileges:true`).
* Rate limiting, body limits, security headers, legacy-surface isolation.
* Secrets via `.env.private-staging` (git-ignored), never in image.
