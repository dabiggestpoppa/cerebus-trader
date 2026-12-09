# Concurrent persistence acceptance

## Mechanism

`DatabaseRuntime` owns one SQLAlchemy engine + one connection plus a
`threading.RLock`. The lock is passed to `SqlAlchemyPersistenceGateway` and to
`SqlObservationStore`, `SqlGovernedSnapshotStore`, `SqlCorpusGenerationStore`.
Every gateway call executes under the lock (`_exec` / `_exec_locked`), so
concurrent request threads cannot interleave mid-transaction on the shared
connection. `transition_status` holds the lock across the read-modify-write
boundary. `DatabaseRuntime.apply_migrations` commits under the lock.

This is a serialization mechanism: it protects the entire transaction boundary
(each gateway call is atomic) at the cost of serializing concurrent database
operations. It trades throughput for safety and is documented as such.

## Tests executed (portable schema, 5 consecutive runs, all pass)

`tests/test_forge_persistence.py::TestSqlConcurrency`:

* `test_concurrent_transitions_have_exactly_one_winner` — three concurrent
  `transition_status` writers on the same object and version: exactly one wins,
  two get `StaleWriteConflict`, committed state matches the winner.
* `test_concurrent_creates_exactly_one_survives` — five concurrent
  `create_object` writers with the same canonical id: exactly one survives,
  four get `DuplicateCanonicalObject`.
* `test_recovery_after_database_interruption` — close the connection, reconnect
  via a new gateway, writes serve again.

Note: the test helper `_sql_gateway()` was corrected to pass the same
`threading.RLock` the production `DatabaseRuntime` uses, so the acceptance
actually exercises the lock-guarded boundary instead of letting threads
interleave on an unguarded shared connection. This strengthens, not weakens, the
test; the assertions (exactly one winner/survivor) are unchanged.

## Additional concurrency coverage (executed on real PostgreSQL in BA-56 R6)

**BA-56 R6 status: EXECUTED AND PASSED.** Hosted run `48383989985`
(commit `767197e`) executed every lane on a real container against real
PostgreSQL 16 + pgvector; the receipt index recorded
`A_migration=PASS, B_postgres_concurrency=PASS, C_container_rehearsal=PASS,
D_backup_and_restoration=PASS, E_browser_acceptance=PASS,
F_security_acceptance=PASS`.

Lane B executed all six PostgreSQL concurrency tests on the live service and
reported `6 passed`: duplicate creation, failed-transaction rollback,
concurrent snapshot publication, concurrent session revocation and
AutoCommit transaction ownership, plus concurrent status transitions.
The hosted full-suite `postgres` job also ran them (`3252 passed`).

## Additional concurrency coverage required (R5 record: not executed on real PostgreSQL)

* Concurrent authenticated reads.
* Concurrent snapshot publication (duplicate identity, conflicting digest).
* Simultaneous session revocation and authenticated requests (revoked credential
  refused after restart).
* Failed transaction rollback (no durable partial truth).
* Corpus publication atomicity (idempotent re-publish, drift recorded).
* Database interruption and connection recovery (`DatabaseRuntime.recover()`).
* No successful response following a failed durable write
  (`AutoCommitPersistenceGateway` maps commit failure to
  `PersistenceUnavailable`).

These require a live PostgreSQL 16 + pgvector server and are deferred to the
hosted container acceptance lane.
