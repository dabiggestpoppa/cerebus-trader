# Private hosting runbook — one authorized private server

## Scope

This runbook deploys the qualified release `CEREBUS PRIVATE ALPHA v0.1.0-rc1` on
one authorized private server. The server is not exposed to the public internet.
Access is by SSH tunnel or an authorized private network only.

This runbook is a procedure. It does not purchase infrastructure, register a
domain, configure external DNS, or touch a remote server. Those are operator
decisions that need separate authorization.

## Release identity to deploy

| Identity | Value |
|---|---|
| Release | `CEREBUS PRIVATE ALPHA v0.1.0-rc1` |
| Qualified code SHA | `767197e5c7a0488c37fbbcfc57a37dc264e4a304` |
| Final evidence commit | `3570edc9ac7224deb774f299d9595072698a9bfe` |
| Hosted execution SHA | `3570edc9ac7224deb774f299d9595072698a9bfe` |
| Schema version | `007` (migrations 001–007) |
| Deployment target | none — chosen by the operator at activation time |

Deploy the approved SHA above. Do not deploy an arbitrary later `forge` HEAD.
A later commit is a different release and needs its own acceptance.

## Host requirements

Full requirements, with measurements and estimates separated, are in
`OPERATOR_ACTIVATION_REQUIREMENTS.md`. Summary:

| Item | Minimum | Recommended |
|---|---|---|
| OS | Ubuntu 22.04 LTS (amd64) | Ubuntu 22.04 LTS (amd64) |
| CPU | 2 vCPU | 4 vCPU |
| Memory | 4 GiB | 8 GiB |
| Storage | 40 GiB | 80 GiB |
| Docker | Engine + Compose v2 plugin | Engine + Compose v2 plugin |

Required utilities on the host: `git`, `docker`, `docker compose`, `curl`,
`openssl` or `python3` (password generation), `sha256sum`, `ssh`.

## 1. Checkout the approved release

```bash
git clone https://github.com/dabiggestpoppa/cerebus-trader.git
cd cerebus-trader
git checkout 3570edc9ac7224deb774f299d9595072698a9bfe

# Prove the checkout is the approved release before anything else.
git rev-parse HEAD
# 3570edc9ac7224deb774f299d9595072698a9bfe
git rev-parse HEAD:app
```

Stop if `git rev-parse HEAD` is not the approved SHA.

## 2. Create the secret file

The compose file needs `CEREBUS_DB_PASSWORD`. Generate a strong password that is
safe inside a database URL (letters and digits only), write it straight to the
file, and never print it, echo it, or pass it on a command line.

```bash
cd /srv/cerebus-trader          # the checkout directory
umask 077                       # new files are owner-only from the first byte

DB_PASSWORD="$(python3 -c 'import secrets,string; a=string.ascii_letters+string.digits; print("".join(secrets.choice(a) for _ in range(40)))')"

cat > .env.private-staging <<EOF
CEREBUS_DB_USER=cerebus
CEREBUS_DB_PASSWORD=${DB_PASSWORD}
CEREBUS_DB_NAME=cerebus
CEREBUS_PORT=8443
CEREBUS_RATE_LIMIT_PER_MINUTE=240
CEREBUS_MAX_BODY_BYTES=1048576
CEREBUS_INFERENCE_MODE=DETERMINISTIC_LOCAL
CEREBUS_PROFILE=PRIVATE_STAGING
FORGE_ENVIRONMENT=staging
EOF

unset DB_PASSWORD
chmod 600 .env.private-staging
ls -l .env.private-staging     # -rw------- 
```

* `.env.private-staging` is git-ignored (`.env.*` with one tracked exception,
  the example file). Never commit it.
* Never place the database URL, password or operator token in image layers,
  logs, readiness responses, CI output, screenshots or chat.
* Every compose command below uses `--env-file .env.private-staging`. Compose
  reads `.env` by default, not this file, so the flag is required.

```bash
COMPOSE="docker compose --env-file .env.private-staging -f docker-compose.private-staging.yml"
```

## 3. Canonical corpus custody

The corpus is proprietary. It is mounted read-only and is never baked into the
image.

```bash
# Transfer over an authorized private channel (SSH or private network) only.
rsync -a --info=progress2 ./corpus-custody/ user@host:/srv/cerebus-trader/corpus/

# Set ownership and keep it read-only for the application user.
sudo chown -R 10001:10001 /srv/cerebus-trader/corpus
sudo chmod -R a-w /srv/cerebus-trader/corpus

# Prove what the container will see.
python3 - <<'PY'
from pathlib import Path
root = Path("corpus")
cards = list((root / "canonical" / "evidence").glob("*.md"))
print("corpus bytes:", sum(p.stat().st_size for p in root.rglob("*") if p.is_file()))
print("evidence cards:", len(cards))
PY
```

Expect 10 evidence cards and about 1.2 MiB. A composition with zero evidence
cards is not a valid private staging corpus.

Do not transmit the corpus to any unauthorized build or analysis environment.

## 4. Startup order (the proven hosted sequence)

Run these steps in this order. Each step must pass before the next one starts.

```bash
# 1. Build the application image from the approved checkout.
$COMPOSE build app migrate

# 2. Start PostgreSQL only.
$COMPOSE up -d postgres

# 3. Verify database health.
for i in $(seq 1 30); do
  if $COMPOSE exec -T postgres pg_isready -U cerebus -d cerebus; then break; fi
  sleep 2
done

# 4. Execute the predefined migration service.
$COMPOSE --profile migrations run --rm migrate

# 5. Verify the schema is current.
$COMPOSE --profile migrations run --rm migrate \
  python -m app.forge.persistence.sql.migrate --check
# compatibility_before=OK, exit 0

# 6. Start the application (the schema is now current).
$COMPOSE up -d app

# 7. Verify operational readiness.
curl -fsS http://127.0.0.1:8443/forge/v1/application/readiness
# HTTP 200 with "status": "READY"
```

Migrations are never applied by application startup. Do not skip step 4 and do
not let the application start on a behind schema.

## 5. Migration commands

The `migrate` service already carries its complete default command:

```
python -m app.forge.persistence.sql.migrate --apply
```

Run the service as authored. Do not append a bare `--apply`, `--status` or
`--check` to the service invocation — that replaces the whole command with a
stand-alone argument and fails.

To inspect or check, override the default command with the complete Python
command:

```bash
# Status only: declared versions, no database writes.
$COMPOSE --profile migrations run --rm migrate \
  python -m app.forge.persistence.sql.migrate --status

# Compatibility check: exit 0 when the schema is current, exit 2 when behind.
$COMPOSE --profile migrations run --rm migrate \
  python -m app.forge.persistence.sql.migrate --check

# Applying is the service default.
$COMPOSE --profile migrations run --rm migrate
```

`--check`, `--status` and `--apply` are mutually exclusive in the module. Pick
exactly one.

## 6. Network binding and exposure

| Element | Value |
|---|---|
| Application inside the container | `0.0.0.0:8000` |
| Host publication | `127.0.0.1:8443:8000` (loopback only) |
| PostgreSQL | not published; internal compose network only |

The container process listens on `0.0.0.0:8000` so the Docker forwarder can
reach it. This is not public exposure: the host port is bound to `127.0.0.1`
only, and PostgreSQL has no host port at all.

Verify that nothing listens publicly:

```bash
sudo ss -lntp | grep -E ':(8443|5432)\b'
# expect 127.0.0.1:8443 for the app; no 5432 listener on the host
$COMPOSE ps
# postgres has no published port column; app shows 127.0.0.1:8443->8000/tcp
```

Do not add a `ports:` entry to the `postgres` service. Do not change the app
publication to `0.0.0.0`.

## 7. Operator provisioning

Provision from inside the application container. The container already holds the
compose-internal database URL (`postgres:5432`), which the host cannot resolve. A
host-side `--url` with `@postgres:5432` will fail with a name-resolution error.

```bash
install -d -m 700 .secrets

# Session token is written inside the container, then copied out owner-only.
$COMPOSE exec -T app python -m scripts.ba55_provision_operator provision \
  --email ops@example.invalid --role RESEARCH_ADMIN --ttl-minutes 60 \
  --token-out /tmp/operator.token

$COMPOSE exec -T app cat /tmp/operator.token > .secrets/operator.token
chmod 600 .secrets/operator.token
$COMPOSE exec -T app rm -f /tmp/operator.token
```

* No default administrative account exists. Provision explicitly.
* The raw bearer token is issued once. Only its SHA-256 digest is stored.
* Session lifetime is bounded (1–1440 minutes). Choose the shortest workable TTL.
* Keep `.secrets/operator.token` owner-only and out of the report, out of shell
  history, out of logs and out of screenshots.

Verify the session and inspect identity counts without printing the token:

```bash
curl -s -o /dev/null -w '%{http_code}\n' \
  -H "Authorization: Bearer $(cat .secrets/operator.token)" \
  http://127.0.0.1:8443/forge/v1/ask/session/verify
# 200

$COMPOSE exec -T app python -m scripts.ba55_provision_operator status
# {"schema": "OK", "operators": 1, "sessions": 1, "active_sessions": 1}
```

Revoke a session when work ends:

```bash
$COMPOSE exec -T app python -m scripts.ba55_provision_operator revoke-token \
  --token-out /tmp/operator.token      # if the token file is still in the container
```

If the token file was removed from the container, revoke by session id from the
`status` and provision receipt output:

```bash
$COMPOSE exec -T app python -m scripts.ba55_provision_operator revoke \
  --session-id <session_id>
```

Revocation is durable: the revoked credential stays invalid after a restart.

## 8. Browser access

The terminal route is:

```
http://127.0.0.1:8443/cerebus
```

Access it through an authorized private network or an SSH tunnel:

```bash
ssh -N -L 8443:127.0.0.1:8443 user@private-host
# then open http://127.0.0.1:8443/cerebus locally
```

Desktop and mobile are the same HTTP surface. Mobile is a viewport
consideration, not a separate endpoint.

## 9. Restart

```bash
$COMPOSE restart app
curl -fsS http://127.0.0.1:8443/forge/v1/application/readiness
```

Sessions, snapshots and observations are database-backed and survive a restart.
A revoked credential stays invalid.

## 10. Backup

Write backups to an authorized destination outside the compose volumes, with
owner-only permissions.

```bash
install -d -m 700 /srv/cerebus-backups
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="/srv/cerebus-backups/cerebus_${STAMP}.dump"

$COMPOSE exec -T postgres pg_dump -U cerebus -d cerebus -Fc > "$OUT"
chmod 600 "$OUT"
sha256sum "$OUT" > "$OUT.sha256"
cat "$OUT.sha256"
```

Record three things for every backup: the file name, the SHA-256 digest, and the
approved release SHA that produced it. A backup file is a copy of proprietary
material — store it only on an authorized destination.

## 11. Restoration into an isolated target

Never restore over the source database. Restore into a separate database, verify
identities and digests, then drop the target.

```bash
COMPOSE="docker compose --env-file .env.private-staging -f docker-compose.private-staging.yml"
DUMP="/srv/cerebus-backups/cerebus_20261209T120000Z.dump"

# 1. Verify the backup file before it is used.
sha256sum -c "${DUMP}.sha256"

# 2. Create an isolated target database.
RESTORE_DB="cerebus_restore_$(date -u +%Y%m%d%H%M%S)"
$COMPOSE exec -T postgres psql -U cerebus -d postgres -v ON_ERROR_STOP=1 \
  -c "CREATE DATABASE ${RESTORE_DB};"

# 3. Restore into the isolated target, from inside the postgres container.
$COMPOSE exec -T postgres pg_restore -U cerebus -d "${RESTORE_DB}" \
  --no-owner --exit-on-error < "$DUMP"

# 4. Verify the migration chain is the qualified chain.
$COMPOSE exec -T postgres psql -U cerebus -d "${RESTORE_DB}" -tAc \
  "SELECT string_agg(version::text, ',' ORDER BY version) FROM forge_schema_migrations;"
# 1,2,3,4,5,6,7

# 5. Compare identity digests with the source.
$COMPOSE exec -T postgres psql -U cerebus -d "${RESTORE_DB}" -tAc \
  "SELECT snapshot_id || ' ' || snapshot_digest FROM forge_model_snapshots ORDER BY 1;" > /tmp/restore_snapshots.txt
$COMPOSE exec -T postgres psql -U cerebus -d cerebus -tAc \
  "SELECT snapshot_id || ' ' || snapshot_digest FROM forge_model_snapshots ORDER BY 1;" > /tmp/source_snapshots.txt
diff /tmp/source_snapshots.txt /tmp/restore_snapshots.txt && echo "snapshot digests identical"
rm -f /tmp/source_snapshots.txt /tmp/restore_snapshots.txt

# 6. Compare identity row counts.
for t in canonical_objects forge_users forge_sessions forge_corpus_generations forge_market_observations; do
  src="$($COMPOSE exec -T postgres psql -U cerebus -d cerebus -tAc "SELECT COUNT(*) FROM $t;")"
  dst="$($COMPOSE exec -T postgres psql -U cerebus -d "${RESTORE_DB}" -tAc "SELECT COUNT(*) FROM $t;")"
  printf '%s source=%s restored=%s\n' "$t" "$src" "$dst"
done

# 7. Revoked sessions must still be revoked in the restored copy.
$COMPOSE exec -T postgres psql -U cerebus -d "${RESTORE_DB}" -tAc \
  "SELECT COUNT(*) FROM forge_sessions WHERE revoked_at IS NOT NULL;"

# 8. Drop the isolated target when verification is done.
$COMPOSE exec -T postgres psql -U cerebus -d postgres -v ON_ERROR_STOP=1 \
  -c "DROP DATABASE ${RESTORE_DB};"
```

A restore is accepted only when the migration chain, the snapshot digests and the
identity row counts match the source. Do not accept a restore on the basis that
`pg_restore` exited 0.

## 12. Rollback

Never assume an older image can read a newer schema. Prove compatibility first.

```bash
OLD_SHA=<approved previous release SHA>

# Build the older image from its own commit, in a separate worktree.
git worktree add /srv/cerebus-previous "$OLD_SHA"
(cd /srv/cerebus-previous && docker build -t "cerebus-private-staging:${OLD_SHA}" .)

# Ask the older image whether it can consume the current schema.
cat > docker-compose.rollback.yml <<EOF
services:
  app:
    image: cerebus-private-staging:${OLD_SHA}
EOF

$COMPOSE -f docker-compose.rollback.yml run --rm --no-deps app \
  python -m app.forge.persistence.sql.migrate --check
# exit 0 → the older image accepts the current schema; revert is allowed
# exit 2 → the schema is newer than the image; do NOT revert, roll forward
```

* The database URL comes from the compose environment, so no secret appears on
  the command line.
* Migrations are forward-only. Never delete migration rows or undo a schema
  change to make an older image fit.
* If the older image cannot consume the schema, keep the current release and fix
  forward.
* After a revert, restart the app, verify readiness, and re-run the identity and
  snapshot checks in section 11.

## 13. Upgrade procedure

```bash
# 1. Check out the newly approved SHA.
git fetch origin
git checkout <new_approved_sha>
git rev-parse HEAD

# 2. Rebuild.
$COMPOSE build app migrate

# 3. Apply pending migrations with the predefined service command.
$COMPOSE --profile migrations run --rm migrate

# 4. Verify the schema.
$COMPOSE --profile migrations run --rm migrate \
  python -m app.forge.persistence.sql.migrate --check

# 5. Recreate the application container.
$COMPOSE up -d app

# 6. Verify readiness, sessions and snapshots.
curl -fsS http://127.0.0.1:8443/forge/v1/application/readiness
```

## 14. Log inspection

```bash
$COMPOSE logs --tail=200 app
$COMPOSE logs --tail=200 postgres
```

Application logs are the `cerebus-logs` volume at `/app/logs`. Logs must never
contain the database URL, the operator token or raw provider payloads. Check this
before you share any log excerpt.

## 15. Security posture

* No published PostgreSQL port; internal network only.
* Loopback-only application publication.
* Read-only application root filesystem; writable only for the data and log
  volumes and `/tmp`.
* Non-root process (uid 10001) with `no-new-privileges:true`.
* Rate limiting, body limits, security headers, CSP, legacy-surface isolation.
* Secrets only from `.env.private-staging` (owner-only, git-ignored), never in the
  image.
* No public exposure, no external DNS, no paid provider, no external inference.
