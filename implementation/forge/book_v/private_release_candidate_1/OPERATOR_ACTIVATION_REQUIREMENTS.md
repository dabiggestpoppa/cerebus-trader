# Operator activation requirements

The private release candidate is ready to deploy on an authorized private host,
but activation requires the operator to provide the following. None of these
were supplied or acted on during this build (no remote server access, no
purchase, no external deployment).

## 1. A private server (operator decision — not purchased by this build)

* Reachable only by the operator via SSH tunnel or authorized private network.
* Ubuntu 22.04 LTS (amd64), 2 vCPU, 4 GiB RAM, 40 GiB storage.
* Not exposed to the public internet. No external DNS, no domain.

## 2. Docker and Compose

* Docker Engine + Compose plugin installed and running on the server.
* The operator runs `docker compose -f docker-compose.private-staging.yml ...`.

## 3. PostgreSQL 16 + pgvector

* A PostgreSQL 16 server with the pgvector extension (migration 003 requires
  `CREATE EXTENSION vector`).
* Database, user, and password created by the operator:
  `CEREBUS_DB_NAME`, `CEREBUS_DB_USER`, `CEREBUS_DB_PASSWORD`.

## 4. Canonical corpus

* Transferred to the server over an authorized private channel (SSH tunnel /
  private network).
* Mounted read-only at `/app/corpus` by compose. Not baked into the image.
* Proprietary research must not be transmitted to an unauthorized environment.

## 5. Secrets

`.env.private-staging` on the server (git-ignored, never committed):

```
CEREBUS_DB_USER=cerebus
CEREBUS_DB_PASSWORD=<operator secret>
CEREBUS_DB_NAME=cerebus
CEREBUS_PORT=8443
CEREBUS_PROFILE=PRIVATE_STAGING
FORGE_ENVIRONMENT=staging
```

## 6. Operator provisioning

Run on the server after migrations are applied:

```bash
PYTHONPATH=. python scripts/ba55_provision_operator.py --url \
  postgresql+psycopg2://cerebus:<password>@postgres:5432/cerebus \
  provision --email ops@example.invalid --role RESEARCH_ADMIN --ttl-minutes 60 \
  --token-out /tmp/operator.token
```

* No default administrative account; explicit operator creation only.
* Raw bearer token issued once; only its SHA-256 digest is persisted.
* Session lifetime bounded (1–1440 minutes).
* Revocation durable across restart.

## 7. Deployment

```bash
# 1. Migrations (explicit, before startup)
docker compose -f docker-compose.private-staging.yml --profile migrations run --rm migrate --apply

# 2. Start
docker compose -f docker-compose.private-staging.yml up -d

# 3. Health (via SSH tunnel to 127.0.0.1:8443)
curl -fsS http://127.0.0.1:8443/forge/v1/application/readiness
```

## What the operator must NOT do

* Do not open the service to the public internet.
* Do not purchase infrastructure or register a domain without authorization.
* Do not configure external DNS or modify a remote server without authorization.
* Do not enable external inference or paid providers.
* Do not run live provider calls or trading execution.

## Authorization boundary

The private release candidate is **not** commercial production authorization.
External server activation requires separate operator authorization. This build
completes everything possible before that authorization so that activating an
authorized private host becomes a deployment operation rather than another
software-development project.
