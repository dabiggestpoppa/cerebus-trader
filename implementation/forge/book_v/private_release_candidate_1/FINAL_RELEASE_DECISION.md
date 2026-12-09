# Final release decision

## Verdict

**`PRIVATE_RELEASE_CANDIDATE_QUALIFIED_AWAITING_HOST_AUTHORIZATION`**

## Why the verdict moved

BA-56 R5 left three named dependencies unqualified: no container runtime, no
real PostgreSQL and no reachable hosted CI from the build host. BA-56 R6 closed
them on disposable hosted infrastructure. Every deployment lane now executes
against a real container, a real PostgreSQL 16 + pgvector service, and a real
mounted canonical corpus, and every one of them passed.

| Named dependency | R5 state | R6 state |
|---|---|---|
| `docker` container runtime | not executed | **EXECUTED AND PASSED** on GitHub Actions (Lane C) |
| `postgresql` 16 + `pgvector` | not executed | **EXECUTED AND PASSED** (migration chain 001–007, Lanes A/B/D) |
| hosted CI | unreachable | **EXECUTED AND PASSED** (FORGE Tests + Private Deployment Acceptance) |

## Exact source commit

Branch `forge`, code commit verified by hosted CI:
`767197e5c7a0488c37fbbcfc57a37dc264e4a304`

This document is committed after that code commit; it changes no source,
schema, workflow or test. The verified code identity is `767197e`.

## Hosted CI identities (executed, not reported)

FORGE Tests — run `48383990007` (commit `767197e`):
* `test` job `148589336094` — SUCCESS — **3217 passed, 40 skipped, 0 failed**
* `postgres` job `148589335554` — SUCCESS — **3252 passed, 5 skipped, 0 failed**
  (full suite on live PostgreSQL), then integration evidence 19 passed and
  II.3 identity/session evidence 7 passed.

Private Deployment Acceptance — run `48383989985` (commit `767197e`):
* `private-deployment-acceptance` job `148589335471` — SUCCESS
* Receipt index (`ba56-private-deployment-acceptance-receipts`):
  `A_migration=PASS`, `B_postgres_concurrency=PASS`,
  `C_container_rehearsal=PASS`, `D_backup_and_restoration=PASS`,
  `E_browser_acceptance=PASS`, `F_security_acceptance=PASS`,
  `source_sha=767197e5c7a0488c37fbbcfc57a37dc264e4a304`.
* Lane B executed all six PostgreSQL concurrency tests on the live service:
  `6 passed`. The test bodies ran; they are not skipped and not mocked.
* Lane E (Chromium against the PostgreSQL-backed container) reported
  `research inventory carries evidence count=10` and passed every check.
* Lane D restore receipt: `result=PASS` with migration chain `[1..7]`,
  canonical record hash, revoked-session state, corpus generation identity,
  model snapshot digest and market observation identity all equal to source.

## Fixes that made the lanes reachable

1. **Cross-platform integrity pinning.** The amended Book II source pins were
   recorded over CRLF bytes, so they only matched a Windows worktree. The guard
   now hashes one canonical byte form (LF normalised, rendered as CRLF) AND the
   exact committed git blob, for both `lifecycle.py` and `gateway.py`. A
   deterministic LF/CRLF/mixed equivalence test and a mutation test were added.
   Historical identities are preserved: the Book II historical tree pin, the
   pinned pre-amendment commit and the historical lifecycle pin are unchanged.
   `fetch-depth: 0` is requested by both FORGE Tests jobs so historical
   verification runs instead of silently skipping.
2. **PostgreSQL fixtures.** The five concurrency tests that requested a
   non-existent `gateway` fixture now use a real module fixture that requires
   `FORGE_TEST_DATABASE_URL`, asserts a PostgreSQL dialect, applies the current
   migration chain, commits initialization before independent worker
   connections read it, tokens every identity per run, deletes only its own
   rows (never a truncate) and closes every connection and engine.
3. **Atomic object creation.** `create_object` performs reference validation,
   existence check, insert, reference rows and pending-transaction registration
   inside one critical section of the existing re-entrant lock. The caller's
   transaction boundary is unchanged; independent connections are still decided
   by the real primary key, and a losing writer receives either
   `DuplicateCanonicalObject` or the database uniqueness violation.
4. **Atomic session revocation.** The revoke update is a compare-and-set on
   `revoked_at IS NULL`, so two concurrent revokers can never both report a
   `TRANSITION`; the loser reports the established `NO_CHANGE`.
5. **Idempotent snapshot publication.** A concurrent primary-key race is no
   longer masked as `SnapshotStoreUnavailable`; the loser re-reads and returns
   the identical row, and a conflicting digest is rejected.
6. **Workflow receipts and duplication.** Exactly one Lane B execution step
   remains. Every lane records `PASS`, `FAIL` or `NOT_EXECUTED` from its own
   step outcome, and the receipt index carries the source SHA. The job and the
   long operations have bounded timeouts; cleanup still always runs.

## Local regression (executed at `767197e`)

`python -m pytest -q` — **3217 passed, 40 skipped, 0 failed**.

* Frozen-integrity module: 26 passed, including the LF/CRLF equivalence and the
  mutation test; also 3 passed with both pinned sources rewritten to LF.
* Repeated concurrent SQLite acceptance, barrier-synchronised, 200 iterations
  each: object creation 200/200 exactly one survivor; transitions 200/200
  exactly one winner.
* All six PostgreSQL concurrency tests collect and resolve their fixture; with
  a non-PostgreSQL URL the fixture refuses (`expected a real PostgreSQL engine,
  got 'sqlite'`) instead of substituting SQLite.

## What remains

Only the operator decision: authorize a private host, transfer the corpus over
an authorized private channel, provide secrets and provision the operator.

* No public deployment, no public URL, no remote server activation.
* No paid service, no external inference, no proprietary corpus transmission.
* No migration against an operator database; every rehearsal database was
  created for the run and dropped after it.
* No gate was closed or weakened: `EV-GATE-01`, `EV-GATE-07`, `EV-GATE-09`
  remain OPEN and `BG-C` remains BLOCKED. PRODUCTION stays blocked.
  `GET /forge/v1/application/profile` still reports
  `deployment_authorized: false`.

## Remaining named failures

None. No lane is declared qualified that did not execute.
