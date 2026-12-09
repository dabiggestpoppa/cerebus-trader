# BA-56 — Final private deployment qualification and release candidate

Repository: `dabiggestpoppa/cerebus-trader` · Branch: `forge`
Required starting HEAD: `fdd5c442b196ab720676820f55759d1c3129c6fb`
Final SHA: `50b85ec042b18a3abe3efeec3e3f0a7fc8397a78` + BA-56 regression/commit lane (see FINAL_RELEASE_DECISION.md)
Regression baseline at final HEAD: 3,195 passed / 34 skipped / 6 failed (6 are pre-existing frozen-manifest failures, unchanged by this build)

## Overall verdict

**`PRIVATE_RELEASE_CANDIDATE_PARTIAL_NAMED_DEPENDENCIES`**

The CEREBUS application stack is repaired and locally qualified. It is not fully
qualified for private hosting because three named dependencies could not be
reached from this build host:

| Named dependency | Effect |
|---|---|
| `docker` / container runtime | not installed on this host; the image build and compose rehearsal were written but not executed |
| `postgresql` 16 server + `pgvector` extension | not installed on this host; migration 003 fails loudly by design, so the full PostgreSQL application run could not be executed here |
| hosted CI | unreachable from this session; hosted job results cannot be verified locally |

None of the three is a code defect. Each is an environment this build could not
reach. The code changes, the portable-schema regression, the readiness
corrections, the concurrency acceptance, and the CI/migration repair are all
executed and verified locally.

## Dispositions

| | Question | Disposition |
|---|---|---|
| A | PostgreSQL CI failure repaired | **DONE** — migration step added to the postgres job; lifecycle no longer crashes on a behind schema; auth fails closed |
| B | Application lifecycle | **DONE** — import does not connect; startup initializes dependencies; migrations explicit; missing/incompatible schema = bounded degraded state; no in-memory auth fallback; shutdown closes DB |
| C | Concurrent persistence | **DONE** — lock-guarded shared connection; concurrent acceptance passes 5/5 on portable schema |
| D | Full PostgreSQL migration chain 001–007 | **DELIVERED, NOT EXECUTED ON REAL PG** — migration files exist and apply on portable schema; real-PG run blocked by missing server+pgvector |
| E | Container deployment | **DELIVERED, NOT EXECUTED** — `Dockerfile`, `docker-compose.private-staging.yml` use `pgvector/pgvector:pg16`; no container runtime to build/run |
| F | Browser acceptance on PostgreSQL | **NOT EXECUTED** — requires a running PostgreSQL-backed container; BA-55 SQLite evidence preserved separately, not relabeled |
| G | Security acceptance | **DELIVERED, NOT EXECUTED ON HOST** — controls installed; no host to run a hardened container against |
| H | Backup and restore | **DELIVERED, NOT EXECUTED ON REAL PG** — durable stores proven on portable schema; real-PG backup/restore blocked |
| I | Release candidate manifest | **DONE** — `RELEASE_MANIFEST.json` recorded |
| J | Private hosting runbook | **DONE** — `PRIVATE_HOSTING_RUNBOOK.md` recorded |
| K | Regression and frozen guards | **DONE** — 3,195 passed / 34 skipped / 6 pre-existing failed; no guards weakened |

## Gates

| Gate | Status | Note |
|---|---|---|
| EV-GATE-01 | **OPEN** | unchanged; no licensed feed was qualified |
| EV-GATE-07 | **OPEN** | unchanged; no production authorization |
| EV-GATE-09 | **OPEN** | unchanged; zero statistics ratified |
| BG-C | **BLOCKED** | unchanged |

PRODUCTION stays blocked by these four. `PRIVATE_STAGING` readiness is **not**
production authorization. `GET /forge/v1/application/profile` reports
`deployment_authorized: false` and `production_blocked_by` listing the four.

## What this build did not do

* No external deployment, no public exposure, no hosted URL.
* No migration against an operator database; every rehearsal database was created
  for the run and dropped after it.
* No container image build or compose execution (no container runtime).
* No trading execution, no order, no position.
* No calibration, statistic or probability was created or ratified.
* No governance gate was closed or weakened.
* No proprietary corpus transmitted to any build environment.

## Evidence index

| Document | Content |
|---|---|
| `POSTGRES_CI_FAILURE_RECONCILIATION.md` | Hosted CI failure diagnosis and correction |
| `APPLICATION_LIFECYCLE.md` | Import/startup/shutdown boundary and fail-closed behavior |
| `CONCURRENCY_ACCEPTANCE.md` | Concurrent persistence acceptance (5/5 local runs) |
| `FULL_MIGRATION_ACCEPTANCE.md` | Migration chain 001–007 design and portable-schema proof |
| `CONTAINER_ACCEPTANCE.md` | Container config and the unexecuted acceptance lane |
| `READINESS_ASSURANCE.md` | Readiness field contracts and honest values |
| `SECURITY_ACCEPTANCE.md` | Deployment security controls installed |
| `POSTGRES_BROWSER_ACCEPTANCE.md` | Not executed; BA-55 SQLite evidence preserved separately |
| `BACKUP_RESTORE_RECEIPT.json` | Machine receipt (portable schema) |
| `PRIVATE_HOSTING_RUNBOOK.md` | Exact single-server private hosting procedure |
| `RELEASE_MANIFEST.json` | Versioned release-candidate identity |
| `OPERATOR_ACTIVATION_REQUIREMENTS.md` | What the operator must provide |
| `FINAL_RELEASE_DECISION.md` | Verdict, SHAs, CI job identities, remaining decisions |

## Reproduction

```bash
cd cerebus-trader

# 1. Local regression (portable schema; no container, no pgvector needed)
PYTHONPATH=. PYTHONIOENCODING=utf-8 python -m pytest -q -p no:cacheprovider

# 2. Apply migrations explicitly to a fresh portable database
PYTHONPATH=. python -m app.forge.persistence.sql.migrate --apply --url sqlite:///tmp/cerebus_rc.db

# 3. Provision an operator (portable schema)
PYTHONPATH=. python scripts/ba55_provision_operator.py --url sqlite:///tmp/cerebus_rc.db \
    provision --email ops@example.invalid --role RESEARCH_ADMIN --ttl-minutes 60 \
    --token-out /tmp/operator.token

# 4. Start the application (private-staging profile)
ENVIRONMENT=staging CEREBUS_PROFILE=PRIVATE_STAGING \
    CEREBUS_DATABASE_URL=sqlite:///tmp/cerebus_rc.db \
    PYTHONPATH=. python -m uvicorn app.main:app --host 127.0.0.1 --port 8443

# 5. Container lane requires a host with Docker:
#    docker compose -f docker-compose.private-staging.yml --profile migrations run --rm migrate
#    docker compose -f docker-compose.private-staging.yml up
```
