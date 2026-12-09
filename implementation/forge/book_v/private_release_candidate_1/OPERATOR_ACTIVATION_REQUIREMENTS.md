# Operator activation packet — first authorized private host

This packet holds everything an operator needs to activate one private host for
`CEREBUS PRIVATE ALPHA v0.1.0-rc1`. Nothing here has been executed against a
remote server. No infrastructure was purchased, no host was contacted, and no
proprietary corpus left an authorized environment.

Values are marked **[measured]** when they were observed on this build or in the
hosted acceptance runs, and **[estimate]** when they are engineering judgement
that no measurement supports yet.

## 1. Release identity to activate

| Identity | Value |
|---|---|
| Release | `CEREBUS PRIVATE ALPHA v0.1.0-rc1` |
| Qualified code SHA | `767197e5c7a0488c37fbbcfc57a37dc264e4a304` |
| Final evidence commit | `3570edc9ac7224deb774f299d9595072698a9bfe` |
| Hosted execution SHA | `3570edc9ac7224deb774f299d9595072698a9bfe` |
| Schema version | `007` |
| Operator disposition | `PRIVATE_HOST_ACTIVATION_PREPARED_AWAITING_OPERATOR_AUTHORIZATION` |

Hosted evidence: FORGE Tests run `48386191263` (standard job `148597223433`,
3217 passed / 40 skipped / 0 failed; PostgreSQL job `148597222986`, 3252 passed /
5 skipped / 0 failed, plus 19 and 7 additional PostgreSQL evidence tests) and
Private Deployment Acceptance run `48386191295` (job `148597222863`), with lanes
`A`–`F` all `PASS` at `source_sha=3570edc`.

## 2. Minimum server requirements [estimate]

| Item | Minimum | Basis |
|---|---|---|
| CPU | 2 vCPU | one uvicorn worker, one PostgreSQL instance, one build |
| Memory | 4 GiB | PostgreSQL shared buffers + application + build step |
| Storage | 40 GiB | OS, image, database, backups, corpus (corpus is 1.2 MiB) |
| Architecture | amd64 (`x86_64`) | the tested target |

These minimums are estimates. No host of this size has run the release yet.

## 3. Recommended server requirements [estimate]

| Item | Recommended |
|---|---|
| CPU | 4 vCPU |
| Memory | 8 GiB |
| Storage | 80 GiB |
| Network | private network or SSH reachable, no public ingress |
| Backups | separate volume or destination, owner-only |

The recommendation leaves room for the image build on the host, PostgreSQL
growth and a second copy of the database for restore verification.

## 4. Required operating system [estimate]

**Ubuntu 22.04 LTS (amd64).** This is the tested target for the compose
procedure. Another Linux with Docker Engine and the Compose v2 plugin should
work, but no other distribution has been exercised and none is claimed.

## 5. Required installed utilities [measured against this procedure]

| Utility | Use |
|---|---|
| `git` | check out the approved SHA and build an older image for rollback |
| `docker` + `docker compose` (v2 plugin) | build, run and inspect the services |
| `curl` | readiness and authenticated surface checks |
| `python3` | URL-safe database password generation |
| `sha256sum` | backup digest and restore verification |
| `ssh` | operator access and the tunnel to `127.0.0.1:8443` |
| `rsync` | corpus transfer over the authorized channel |

## 6. Estimated storage requirements

| Component | Value | Kind |
|---|---|---|
| Application source tree | 7.7 MiB (`app/`), 9.0 KiB (`configs/`) | [measured] |
| Canonical corpus | 1.2 MiB, 10 evidence cards | [measured] |
| Application image | roughly 1.0–1.5 GiB | [estimate] — not measured, no container runtime on the build host |
| PostgreSQL data, initial | under 200 MiB | [estimate] |
| PostgreSQL data with market observations | grows with observation volume; plan 2–5 GiB per year of private use | [estimate] |
| One backup file | about the size of the database | [estimate] |
| Logs | tens of MiB per month at private usage | [estimate] |

Plan 40 GiB minimum and 80 GiB recommended. Re-measure on the host after the
first week and after the first backup.

## 7. Repository access requirements

* Read access to `github.com/dabiggestpoppa/cerebus-trader` on the `forge` branch.
* The ability to check out `3570edc9ac7224deb774f299d9595072698a9bfe` exactly.
* A deploy credential, if the host is not already authorized. Do not place that
  credential in the image, in `.env.private-staging`, in logs, or in this record.

## 8. Private network and SSH access requirements

* One host reachable only by the operator: SSH key access, or an authorized
  private network (VPN or equivalent).
* No public ingress, no external DNS record, no domain registration.
* Operator tunnel: `ssh -N -L 8443:127.0.0.1:8443 user@private-host`.
* Host firewall: allow SSH from the operator only. Do not open 8443 or 5432.

## 9. Canonical corpus custody

| Rule | Detail |
|---|---|
| Transfer | authorized private channel only (SSH or private network) |
| Location | `/srv/cerebus-trader/corpus`, mounted read-only at `/app/corpus` |
| Ownership | uid/gid 10001, write permission removed |
| Image | never contains corpus material |
| Expectation | 10 evidence cards, composition status `READY` |
| Prohibition | no transfer to an unauthorized build, analysis or model environment |

## 10. Secret provisioning

| Secret | Lifecycle | Storage |
|---|---|---|
| `CEREBUS_DB_PASSWORD` | durable; generated once at activation, 40 characters | `.env.private-staging`, mode `600` |
| `CEREBUS_DB_USER`, `CEREBUS_DB_NAME` | durable | same file |
| Operator bearer token | temporary; bounded TTL (1–1440 min), revocable | `.secrets/operator.token`, mode `600` |
| Repository deploy credential | durable | host credential store, not the compose file |

Generate the database password without printing it:

```bash
umask 077
DB_PASSWORD="$(python3 -c 'import secrets,string; a=string.ascii_letters+string.digits; print("".join(secrets.choice(a) for _ in range(40)))')"
printf 'CEREBUS_DB_PASSWORD=%s\n' "$DB_PASSWORD" >> .env.private-staging
unset DB_PASSWORD
chmod 600 .env.private-staging
```

The password is letters and digits only, so it needs no URL escaping inside
`postgresql+psycopg2://`. It must never appear on a command line, in a report, in
a log or in chat.

## 11. Exact installation and startup sequence

Run this once, on the authorized host only.

```bash
# ---------- 0. prerequisites ----------
sudo apt-get update
sudo apt-get install -y git curl rsync python3
docker --version && docker compose version

# ---------- 1. exact release checkout ----------
git clone https://github.com/dabiggestpoppa/cerebus-trader.git /srv/cerebus-trader
cd /srv/cerebus-trader
git checkout 3570edc9ac7224deb774f299d9595072698a9bfe
git rev-parse HEAD     # must equal the approved SHA

# ---------- 2. secrets (owner-only, never printed) ----------
umask 077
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

COMPOSE="docker compose --env-file .env.private-staging -f docker-compose.private-staging.yml"

# ---------- 3. corpus into custody (authorized channel only) ----------
# rsync -a ./authorized-corpus/ user@private-host:/srv/cerebus-trader/corpus/
sudo chown -R 10001:10001 corpus
sudo chmod -R a-w corpus

# ---------- 4. build ----------
$COMPOSE build app migrate

# ---------- 5. database ----------
$COMPOSE up -d postgres
for i in $(seq 1 30); do
  $COMPOSE exec -T postgres pg_isready -U cerebus -d cerebus && break
  sleep 2
done

# ---------- 6. migrations (predefined service command) ----------
$COMPOSE --profile migrations run --rm migrate
$COMPOSE --profile migrations run --rm migrate \
  python -m app.forge.persistence.sql.migrate --check     # exit 0

# ---------- 7. application ----------
$COMPOSE up -d app
curl -fsS http://127.0.0.1:8443/forge/v1/application/readiness   # 200 READY

# ---------- 8. operator ----------
install -d -m 700 .secrets
$COMPOSE exec -T app python -m scripts.ba55_provision_operator provision \
  --email ops@example.invalid --role RESEARCH_ADMIN --ttl-minutes 60 \
  --token-out /tmp/operator.token
$COMPOSE exec -T app cat /tmp/operator.token > .secrets/operator.token
chmod 600 .secrets/operator.token
$COMPOSE exec -T app rm -f /tmp/operator.token

# ---------- 9. exposure check ----------
sudo ss -lntp | grep -E ':(8443|5432)\b'   # 127.0.0.1:8443 only, no 5432

# ---------- 10. browser ----------
# ssh -N -L 8443:127.0.0.1:8443 user@private-host
# open http://127.0.0.1:8443/cerebus

# ---------- 11. first backup ----------
install -d -m 700 /srv/cerebus-backups
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="/srv/cerebus-backups/cerebus_${STAMP}.dump"
$COMPOSE exec -T postgres pg_dump -U cerebus -d cerebus -Fc > "$OUT"
chmod 600 "$OUT"
sha256sum "$OUT" > "$OUT.sha256"
```

## 12. Recovery procedure

This is the separate procedure for a failure after activation. It never restores
over the live database.

```bash
cd /srv/cerebus-trader
COMPOSE="docker compose --env-file .env.private-staging -f docker-compose.private-staging.yml"

# ---------- A. assess ----------
$COMPOSE ps
$COMPOSE logs --tail=200 app
$COMPOSE logs --tail=200 postgres
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8443/forge/v1/application/readiness

# ---------- B. restart the application only ----------
$COMPOSE restart app
curl -fsS http://127.0.0.1:8443/forge/v1/application/readiness

# ---------- C. if the schema is behind, apply it ----------
$COMPOSE --profile migrations run --rm migrate
$COMPOSE --profile migrations run --rm migrate \
  python -m app.forge.persistence.sql.migrate --check
$COMPOSE restart app

# ---------- D. if the database must be rebuilt ----------
# Restore into an ISOLATED database, verify, then swap names deliberately.
DUMP=/srv/cerebus-backups/cerebus_<stamp>.dump
sha256sum -c "${DUMP}.sha256"

RESTORE_DB="cerebus_restore_$(date -u +%Y%m%d%H%M%S)"
$COMPOSE exec -T postgres psql -U cerebus -d postgres -v ON_ERROR_STOP=1 \
  -c "CREATE DATABASE ${RESTORE_DB};"
$COMPOSE exec -T postgres pg_restore -U cerebus -d "${RESTORE_DB}" \
  --no-owner --exit-on-error < "$DUMP"

# verify chain 1..7, snapshot digests and identity counts before any swap
$COMPOSE exec -T postgres psql -U cerebus -d "${RESTORE_DB}" -tAc \
  "SELECT string_agg(version::text, ',' ORDER BY version) FROM forge_schema_migrations;"

# swap only after verification passes, with the application stopped
$COMPOSE stop app
# rename the damaged database aside and the verified one into place (operator
# step; keep the damaged copy until the release is confirmed healthy)
$COMPOSE exec -T postgres psql -U cerebus -d postgres -v ON_ERROR_STOP=1 \
  -c "ALTER DATABASE cerebus RENAME TO cerebus_damaged_$(date -u +%Y%m%d%H%M%S);"
$COMPOSE exec -T postgres psql -U cerebus -d postgres -v ON_ERROR_STOP=1 \
  -c "ALTER DATABASE ${RESTORE_DB} RENAME TO cerebus;"
$COMPOSE start app
curl -fsS http://127.0.0.1:8443/forge/v1/application/readiness

# ---------- E. if an application image must be reverted ----------
# Require schema compatibility first (see PRIVATE_HOSTING_RUNBOOK.md §12).
cat > docker-compose.rollback.yml <<EOF
services:
  app:
    image: cerebus-private-staging:<approved_previous_sha>
EOF
$COMPOSE -f docker-compose.rollback.yml run --rm --no-deps app \
  python -m app.forge.persistence.sql.migrate --check
# exit 0 → revert allowed.  exit 2 → do not revert; roll forward.

# ---------- F. if the operator token was lost or leaked ----------
$COMPOSE exec -T app python -m scripts.ba55_provision_operator revoke-all \
  --user-id <user_id>
# then provision a new bounded session as in step 8
```

Preserve the damaged database until the restored release is confirmed healthy.
Never delete the only copy of a database or a backup.

## 13. First-host acceptance checks (not executed)

These checks must pass on the authorized host before the deployment is called
accepted. None has run. Do not claim any of them until the host exists.

| # | Check | Status |
|---|---|---|
| 1 | Exact approved release identity | **NOT EXECUTED** |
| 2 | Container image identity (local image ID recorded) | **NOT EXECUTED** |
| 3 | PostgreSQL 16 and pgvector present | **NOT EXECUTED** |
| 4 | Schema compatibility `007` | **NOT EXECUTED** |
| 5 | Canonical corpus generation (`READY`, 10 evidence cards) | **NOT EXECUTED** |
| 6 | Durable operator provisioning | **NOT EXECUTED** |
| 7 | Private network accessibility | **NOT EXECUTED** |
| 8 | Ask CEREBUS authentication | **NOT EXECUTED** |
| 9 | Models and Research inventory | **NOT EXECUTED** |
| 10 | Honest market availability (no qualified live feed claimed) | **NOT EXECUTED** |
| 11 | Snapshot persistence | **NOT EXECUTED** |
| 12 | Durable session revocation | **NOT EXECUTED** |
| 13 | Successful restart | **NOT EXECUTED** |
| 14 | Operational backup and verified restore | **NOT EXECUTED** |
| 15 | No public exposure | **NOT EXECUTED** |
| 16 | No published PostgreSQL port | **NOT EXECUTED** |
| 17 | No secrets in logs | **NOT EXECUTED** |

## 14. What the operator must not do

* Do not expose the service to the public internet or open 8443/5432 publicly.
* Do not register a domain or configure external DNS.
* Do not enable external inference or any paid provider.
* Do not run live provider calls or trading execution.
* Do not transmit the corpus off the authorized host.
* Do not deploy a `forge` commit other than the approved SHA.
* Do not revert an image before the schema compatibility check passes.
* Do not put a token, password or database URL in a report, ticket, log or chat.

## 15. Functional boundaries of this release

The private release is a qualified deployment, not complete trading
intelligence.

* Inference stays deterministic and local.
* Live market status stays unqualified.
* Gold model materialization stays partial.
* Statistics stay unratified.
* No unsupported structural projection is claimed.
* No trade execution is authorized.
* No protected corpus transmission is authorized.

`EV-GATE-01`, `EV-GATE-07` and `EV-GATE-09` remain OPEN. `BG-C` remains BLOCKED.
Commercial production remains unauthorized.

## 16. Authorization boundary

This build completes everything that can be done before host authorization.
The next operation is private hosting on an authorized host, not further platform
development. Activation needs the operator's explicit authorization.
