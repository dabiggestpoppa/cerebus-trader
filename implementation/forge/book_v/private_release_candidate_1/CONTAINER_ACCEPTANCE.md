# Container deployment acceptance

## Image and compose configuration (static qualification)

`Dockerfile`:

* Base `python:3.11-slim`; no proprietary corpus copied into the image (corpus
  is mounted read-only at `/app/corpus` by compose, so the image can never be
  published with the research inside).
* Installs `curl` (health check) and `postgresql-client` (`psql`/`pg_dump` for
  backup and restoration against the internal database).
* `COPY requirements.txt` then `pip install -r requirements.txt`; copies
  `app`, `scripts`, `configs` only — no `.env`, no credentials, no secrets in
  image layers.
* Non-root application process: `useradd cerebus` (uid 10001), `USER cerebus`,
  `chown -R cerebus:cerebus /app`.
* Read-only application filesystem in compose (`read_only: true`) with writable
  volumes `cerebus-data` (`/app/data`) and `cerebus-logs` (`/app/logs`) and
  `tmpfs: /tmp`.
* Read-only canonical corpus mount: `./corpus:/app/corpus:ro`.
* Container-interface binding: uvicorn `--host 0.0.0.0 --port 8000`, so the Docker
  forwarder can reach it. The host publication is loopback only
  (`127.0.0.1:8443:8000`), so this is not public exposure.
* Health check: `curl -fsS http://127.0.0.1:8000/forge/v1/application/readiness`.

`docker-compose.private-staging.yml`:

* `postgres` service: `pgvector/pgvector:pg16` (replaces `postgres:16-alpine`;
  migration 003 requires pgvector). Restart `unless-stopped`. Internal network
  only — **no published PostgreSQL port**. Health check `pg_isready`.
* `migrate` service: profile `migrations`, one-shot, `restart: "no"`,
  `read_only: true`, applies migrations explicitly via
  `python -m app.forge.persistence.sql.migrate --apply`. Not started by `up`.
* `app` service: build from `.`, loopback-published port
  `127.0.0.1:${CEREBUS_PORT:-8443}:8000`, `read_only: true`,
  `security_opt: no-new-privileges:true`, `CEREBUS_PROFILE: PRIVATE_STAGING`,
  secrets via environment (URL/password from `.env.private-staging`, git-ignored,
  never in image layers).

## Acceptance lane (executed in BA-56 R6)

**Status: EXECUTED AND PASSED.** Hosted run `48386191295`
(job `148597222863`, `source_sha=3570edc`) executed every lane on a real container
against real PostgreSQL 16 + pgvector; the receipt index recorded
`A_migration=PASS, B_postgres_concurrency=PASS, C_container_rehearsal=PASS,
D_backup_and_restoration=PASS, E_browser_acceptance=PASS,
F_security_acceptance=PASS`.

No container runtime exists on this build host, so the lane still cannot be
rehearsed locally. The sequence below is what the hosted lane executed, in order,
and what the operator repeats on the authorized host
(`PRIVATE_HOSTING_RUNBOOK.md` §4):

1. Build the application image.
2. Start disposable PostgreSQL with pgvector (`pgvector/pgvector:pg16`).
3. Apply all migrations explicitly (`migrate --profile migrations run --rm`).
4. Verify schema compatibility (`migrate --check` → exit 0).
5. Mount an authorized canonical acceptance corpus (read-only).
6. Provision one temporary acceptance operator (`scripts/ba55_provision_operator.py`).
7. Start the private-staging application.
8. Verify operational readiness (`GET /forge/v1/application/readiness` → 200 READY).
9. Exercise all protected surfaces (Ask, Markets, Models, Research).
10. Restart the application; verify durable session and snapshot continuity.
11. Revoke the session; restart again; confirm revoked credential remains invalid.
12. Backup and restore the database into an isolated target; verify the restored
    generation and snapshot digests.

Do not claim a lane passed unless it actually executed on that host. The hosted
lane above executed; the operator host has not.

## Secrets

No database URL, operator token, proprietary prompt or raw provider payload in
image layers. `.env.private-staging` is git-ignored; only the example file is
tracked and contains no real credentials.
