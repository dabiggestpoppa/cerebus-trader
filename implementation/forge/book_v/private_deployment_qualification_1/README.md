# BA-55 — Durable infrastructure and private deployment qualification

Repository: `dabiggestpoppa/cerebus-trader` · Branch: `forge`
Required starting HEAD: `ccd02b7d0eb4ddbbb9cba3d4248cb19fcdfb9bc3`
Regression baseline at that HEAD: 3,153 passed / 34 skipped / 0 failed

## Overall verdict

**`PRIVATE_STAGING_PARTIAL_NAMED_DEPENDENCIES`**

The CEREBUS application is now durable, authenticated and qualified for a local
private-staging rehearsal. It is not fully qualified, for three named reasons:

| Named dependency | Effect |
|---|---|
| `pgvector` is not installed on this host | the full PostgreSQL migration chain cannot be applied here (migration 003 fails loudly by design) |
| no container runtime on this host | the image build and the compose rehearsal were written but not executed |
| CI host unreachable | the final SHA has no hosted CI result from this session |

The rehearsal was executed on the portable schema (SQLite), which the migrations
declare explicitly, and the BA-55 tables and stores were proven on a real
PostgreSQL 16 server. No schema was forked.

## Dispositions

| | Question | Disposition |
|---|---|---|
| A | Durable PostgreSQL persistence | **DONE** — `DatabaseRuntime` + `AutoCommitPersistenceGateway`; migrations 005–007 |
| B | Durable authentication and revocation | **DONE** — explicit operator CLI, bounded lifetime, revocation durable across restart |
| C | Historical snapshot resolution | **DONE** — `self.store.latest(...)`, governed refusals, no first-instrument fallback |
| D | Separate admissibility axes | **DONE** — fixture/replay never answers a current-market request |
| E | Migration discipline | **DONE** — explicit CLI only; no import or startup side effect |
| F | Container deployment files | **DELIVERED, NOT EXECUTED** — `Dockerfile`, `docker-compose.private-staging.yml` |
| G | Deployment security | **DONE** — bounds, rate limit, headers, CSP, safe envelopes, legacy surfaces isolated |
| H | Frontend acceptance | **DONE** — 27/27 browser checks, 8 screenshots, desktop and mobile |
| I | PostgreSQL rehearsal | **PARTIAL** — PostgreSQL probe 12/12; full chain `BLOCKED_PGVECTOR_UNAVAILABLE` |
| J | Backup and restore integrity | **DONE** — snapshot, revocation and corpus generation survive logical backup |
| K | Regression and frozen guards | **DONE** — 3,196 passed / 34 skipped / 0 failed; guards amended to exact new sets |

## Gates

| Gate | Status |
|---|---|
| EV-GATE-01 | **OPEN** (unchanged) |
| EV-GATE-07 | **OPEN** (unchanged) |
| EV-GATE-09 | **OPEN** (unchanged; no statistic ratified) |
| BG-C | **BLOCKED** (unchanged) |

PRODUCTION stays blocked. External hosting remains BA-56.

## Measured results

```
Full regression          3196 passed / 34 skipped / 0 failed   (baseline 3153 / 34 / 0)
New acceptance tests     43  (tests/test_forge_private_staging_durability.py)
Rehearsal verdicts       15 / 15 PASS   (portable-schema lane)
PostgreSQL probe         12 / 12 PASS   (durable stores proven on PostgreSQL 16)
Browser acceptance       27 / 27 PASS, 8 sanitized screenshots
Migration chain          001-007, BEHIND -> APPLIED -> OK, applied explicitly
Snapshot identity        XAU.GAME.L1_L2_L3.V1@V1:62a492933bf94695
Snapshot digest          sha256:5e607feeb7f08ce0287dd482ba92560399e02c7fb3901e82603f8fcfda76f48b
Corpus generation        CGEN.384739e9035f87b1d45718ab (10 sources, durable record)
```

## Evidence index

| Document | Content |
|---|---|
| `OPERATING_PROFILES.md` | The four profiles and their fixed permissions |
| `DURABLE_PERSISTENCE.md` | Migrations 005–007, runtime, write boundary |
| `DURABLE_AUTHENTICATION.md` | Provisioning, lifetime, revocation, restart proof |
| `SNAPSHOT_PERSISTENCE_AND_HISTORY.md` | Resolution codes, historical lookup, no fallback |
| `INSTRUMENT_ROUTING.md` | Instrument derivation and refusal of substitution |
| `ADMISSIBILITY_AXES.md` | Provenance vs currency, current-market refusal |
| `MIGRATION_OPERATIONS.md` | The explicit CLI, ledger, and negative proofs |
| `PRIVATE_STAGING_REHEARSAL.md` | The executed rehearsal, step by step |
| `POSTGRESQL_LANE.md` | The PostgreSQL probe and the pgvector block |
| `CONTAINER_DEPLOYMENT.md` | Image and compose design, unexecuted |
| `SECURITY_SURFACE.md` | Bounds, headers, CSP, envelopes, legacy isolation |
| `BROWSER_ACCEPTANCE.md` | The 27 browser checks and what each proves |
| `REGRESSION_AND_GUARDS.md` | Test counts and the amended frozen guards |
| `DEPLOYMENT_READINESS_VERDICT.md` | Readiness, blocked lanes, handoff to BA-56 |
| `REHEARSAL_RECEIPT.json` | Machine receipt of the rehearsal |
| `BACKUP_RESTORE_RECEIPT.json` | Machine receipt of backup and restore |
| `POSTGRES_ACCEPTANCE_PROBE.json` | Machine receipt of the PostgreSQL probe |
| `screenshots/BROWSER_ACCEPTANCE.json` | Machine receipt of the browser run |
| `screenshots/*.png` | Eight sanitized screenshots |

## Reproduction

```bash
cd cerebus-trader

# 1. portable-schema rehearsal (no container, no pgvector needed)
PYTHONPATH=. python scripts/ba55_rehearsal.py --sqlite-db /tmp/cerebus_ba55.db \
    --evidence-dir implementation/forge/book_v/private_deployment_qualification_1

# 2. PostgreSQL probe (needs a PostgreSQL superuser URL on this host)
CEREBUS_ADMIN_DATABASE_URL=postgresql+psycopg2://postgres:REPLACE@127.0.0.1:5432/postgres \
    PYTHONPATH=. python scripts/ba55_postgres_probe.py

# 3. private-staging application, operator, browser acceptance
py -3 -m app.forge.persistence.sql.migrate --apply --url sqlite:///C:/tmp/cerebus_ba55_browser.db
PYTHONPATH=. python scripts/ba55_provision_operator.py --url sqlite:///C:/tmp/cerebus_ba55_browser.db \
    provision --email ops@example.invalid --role RESEARCH_ADMIN --ttl-minutes 60 \
    --token-out .secrets/operator.token
ENVIRONMENT=staging CEREBUS_PROFILE=PRIVATE_STAGING \
    CEREBUS_DATABASE_URL=sqlite:///C:/tmp/cerebus_ba55_browser.db \
    PYTHONPATH=. python -m uvicorn app.main:app --host 127.0.0.1 --port 8443
CEREBUS_BASE_URL=http://127.0.0.1:8443 PYTHONPATH=. python scripts/ba55_browser_acceptance.py \
    --token-file .secrets/operator.token \
    --screenshots-dir implementation/forge/book_v/private_deployment_qualification_1/screenshots

# 4. regression
PYTHONPATH=. python -m pytest -q
```

## What this build did not do

* No external deployment, no public exposure, no hosted URL.
* No migration against an operator database; every rehearsal database was
  created for the run and dropped after it.
* No trading execution, no order, no position.
* No calibration, statistic or probability was created or ratified.
* No governance gate was closed or weakened.
