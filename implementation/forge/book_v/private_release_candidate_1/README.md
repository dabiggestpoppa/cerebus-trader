# BA-56 — Final private deployment qualification and release candidate

Repository: `dabiggestpoppa/cerebus-trader` · Branch: `forge`
Approved release SHA to deploy: `3570edc9ac7224deb774f299d9595072698a9bfe`
Qualified code SHA: `767197e5c7a0488c37fbbcfc57a37dc264e4a304`
Final evidence commit = hosted execution SHA: `3570edc9ac7224deb774f299d9595072698a9bfe`
Regression at that SHA: local 3,217 passed / 40 skipped / 0 failed;
hosted `test` job 3,217 passed / 40 skipped; hosted `postgres` job 3,252 passed
/ 5 skipped (full suite on live PostgreSQL).

## Overall verdict

**`PRIVATE_RELEASE_CANDIDATE_QUALIFIED_AWAITING_HOST_AUTHORIZATION`**

BA-56 R6 executed the three dependencies that R5 could not reach, on disposable
hosted infrastructure, and all of them passed:

| Named dependency | R6 result |
|---|---|
| `docker` / container runtime | image built, compose rehearsal executed, Lane C passed |
| `postgresql` 16 server + `pgvector` extension | migration chain 001–007 applied and verified; Lanes A, B and D passed |
| hosted CI | FORGE Tests and Private Deployment Acceptance both executed and passed |

Lanes executed in run `48386191295` (job `148597222863`, `source_sha=3570edc`): `A_migration=PASS`,
`B_postgres_concurrency=PASS` (6 passed on the live service),
`C_container_rehearsal=PASS`, `D_backup_and_restoration=PASS`,
`E_browser_acceptance=PASS`, `F_security_acceptance=PASS`.
Only the operator host authorization remains.

## Dispositions

| | Question | Disposition |
|---|---|---|
| A | PostgreSQL CI failure repaired | **DONE** — migration step added to the postgres job; lifecycle no longer crashes on a behind schema; auth fails closed |
| B | Application lifecycle | **DONE** — import does not connect; startup initializes dependencies; migrations explicit; missing/incompatible schema = bounded degraded state; no in-memory auth fallback; shutdown closes DB |
| C | Concurrent persistence | **DONE** — lock-guarded shared connection; concurrent acceptance passes 5/5 on portable schema |
| D | Full PostgreSQL migration chain 001–007 | **DONE, EXECUTED** — applied, checked and repeated as a no-op on PostgreSQL 16 + pgvector (Runs A and D) |
| E | Container deployment | **DONE, EXECUTED** — image built, compose started in the corrected order, readiness and authenticated surfaces verified |
| F | Browser acceptance on PostgreSQL | **DONE, EXECUTED** — Chromium against the PostgreSQL-backed container with Session B; every check passed (research evidence count=10) |
| G | Security acceptance | **DONE, EXECUTED** — route inventory, durability security tests and container-facing controls all passed |
| H | Backup and restore | **DONE, EXECUTED ON REAL PG** — dump restored into a disposable database; every identity matched the source exactly |
| I | Release candidate manifest | **DONE** — `RELEASE_MANIFEST.json` recorded |
| J | Private hosting runbook | **DONE** — `PRIVATE_HOSTING_RUNBOOK.md` recorded |
| K | Regression and frozen guards | **DONE** — 3,217 passed / 40 skipped / 0 failed; no guard weakened; integrity pins now cross-platform |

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
  for the run and dropped after it, and the restore target was a disposable
  database that was dropped afterwards.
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
| `CONTAINER_ACCEPTANCE.md` | Container config and the executed acceptance lane (Lane C) |
| `READINESS_ASSURANCE.md` | Readiness field contracts and honest values |
| `SECURITY_ACCEPTANCE.md` | Deployment security controls installed |
| `POSTGRES_BROWSER_ACCEPTANCE.md` | Executed: Chromium against the PostgreSQL-backed container, 10 evidence cards (Lane E) |
| `BACKUP_RESTORE_RECEIPT.json` | Machine receipt (portable schema) |
| `PRIVATE_HOSTING_RUNBOOK.md` | Exact single-server private hosting procedure |
| `RELEASE_MANIFEST.json` | Versioned release-candidate identity |
| `OPERATOR_ACTIVATION_REQUIREMENTS.md` | Operator activation packet: requirements, exact startup sequence, recovery procedure, first-host checks |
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
