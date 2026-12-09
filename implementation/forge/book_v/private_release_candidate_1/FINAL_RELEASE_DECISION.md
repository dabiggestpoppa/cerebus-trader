# Final release decision

## Verdict

**`PRIVATE_RELEASE_CANDIDATE_PARTIAL_NAMED_DEPENDENCIES`**

## Reason

The application stack is repaired and locally qualified, but three named
dependencies could not be reached from this build host, so the container
deployment lane, the full real-PostgreSQL migration chain, and the hosted CI
jobs cannot be executed or verified here. None is a code defect.

| Named dependency | Why not qualified | Evidence |
|---|---|---|
| `docker` container runtime | not installed on this host; image not built, compose not run | `CONTAINER_ACCEPTANCE.md` |
| `postgresql` 16 server + `pgvector` | not installed on this host; migration 003 fails loudly by design | `FULL_MIGRATION_ACCEPTANCE.md` |
| hosted CI | unreachable from this session; job results cannot be verified | `POSTGRES_CI_FAILURE_RECONCILIATION.md` |

## Exact source commit

Branch `forge`, final local HEAD:
`50b85ec042b18a3abe3efeec3e3f0a7fc8397a78`
(`impl(ba-56): database concurrency — lock-guarded shared connection`)

Required starting HEAD:
`fdd5c442b196ab720676820f55759d1c3129c6fb`

## CI job identities

Hosted CI run `48207204037` (independently reported, not re-verified here):
* `test`: SUCCESS — `147973998791`
* `postgres`: FAILURE — `147973998470` (root cause: migrations never applied;
  corrected in `.github/workflows/forge-tests.yml` by adding an explicit
  migration step before the test suite)

The corrected `postgres` job has **not** been re-run (hosted CI unreachable
from this session). Its lane is **not declared qualified** until it passes.

## Local regression (executed)

`PYTHONPATH=. PYTHONIOENCODING=utf-8 python -m pytest -q -p no:cacheprovider`

* 3,195 passed / 34 skipped / 6 failed
* The 6 failures are pre-existing frozen-manifest failures
  (`test_frozen_manifests_unchanged` / `test_bv_auth_frozen_upstream_integrity`),
  unchanged by this build and not regressions.
* `TestSqlConcurrency`, `TestForgeLifecycle`, `TestStartupAndReadiness`,
  `TestMigrations`, timing test — all pass.

## What is qualified (executed locally)

* Application lifecycle: import does not connect; startup initializes
  dependencies; migrations explicit; behind/incompatible schema = bounded
  degraded state; no in-memory auth fallback; shutdown closes DB.
* Concurrent persistence: lock-guarded shared connection, 3/3 tests pass 5/5 runs.
* Readiness: honest dependency states; no empty-string-as-ready; no secrets
  leaked.
* Security controls installed (body limit, rate limit, trusted proxies, CSP,
  headers, legacy-surface isolation).
* Migration chain 001–007 defined; portable-schema apply/no-op verified.
* Container config delivered (`pgvector/pgvector:pg16`, loopback binding,
  non-root, read-only fs, postgresql-client).

## What is NOT qualified (not executed on this host)

* Real PostgreSQL 16 + pgvector migration chain 001–007.
* Container image build and compose rehearsal.
* Container deployment acceptance lane (16 steps).
* Browser acceptance on PostgreSQL (BA-55 SQLite evidence preserved separately,
  not relabeled).
* Real-PostgreSQL backup and restore receipt.
* Hosted CI `postgres` job re-run.

## Gates

| Gate | Status |
|---|---|
| EV-GATE-01 | OPEN |
| EV-GATE-07 | OPEN |
| EV-GATE-09 | OPEN |
| BG-C | BLOCKED |

PRODUCTION stays blocked. `PRIVATE_STAGING` readiness is not production
authorization; `GET /forge/v1/application/profile` reports
`deployment_authorized: false`.

## Remaining operator decisions

1. Provision a private server (Ubuntu 22.04, Docker, PostgreSQL 16 + pgvector).
2. Transfer the canonical corpus over an authorized private channel.
3. Provide secrets (`.env.private-staging`) and provision an operator.
4. Run the migration step and start the private-staging composition.
5. Re-run the hosted `postgres` CI job (after the workflow change) and the
   container acceptance lane; declare the lane qualified only when it passes.
6. On success, the verdict may be raised to
   `PRIVATE_RELEASE_CANDIDATE_QUALIFIED_AWAITING_HOST_AUTHORIZATION`.

## External server activation

Requires separate operator authorization. No public deployment, no unauthorized
remote server access, no paid service, no live provider calls, no proprietary
corpus transmission, no trading execution.
