# Durable persistence (§3)

## What changed

| Layer | Before (BA-54) | Now |
|---|---|---|
| Gateway used by the application | `InMemoryPersistenceGateway` | `SqlAlchemyPersistenceGateway` wrapped by `AutoCommitPersistenceGateway` |
| Snapshots | `GovernedSnapshotStore` (RAM) | `SqlGovernedSnapshotStore` over `forge_model_snapshots` |
| Corpus generation | rebuilt in RAM each start | `SqlCorpusGenerationStore` over `forge_corpus_generations` / `forge_corpus_sources` |
| Market observations | none | `SqlObservationStore` over `forge_market_observations` |
| Runtime | one in-memory composition | `DatabaseRuntime` with `status` / `schema` / `last_error` |

The port (`app/forge/persistence/port.py`) is unchanged. No alternate ORM and no
alternate authentication were introduced.

## The write boundary

The SQL gateway deliberately does not commit: a caller owns the transaction, so a
whole canonical batch commits as one unit. An HTTP application needs exactly one
explicit boundary. `AutoCommitPersistenceGateway` provides it:

* a completed call in `WRITE_METHODS` commits;
* reads never commit;
* a call inside an explicit `transaction()` does not commit early — that
  transaction still owns its commit or rollback;
* a failed commit raises `PersistenceUnavailable`, so a write is never reported as
  successful when it did not become durable.

This boundary was added because the rehearsal proved the defect: before it,
revocation and the corpus generation were lost on restart. `PRIVATE_STAGING_REHEARSAL.md`
records the correction and the re-run.

Each durable store also commits its own unit (`SqlGovernedSnapshotStore._commit`,
`SqlCorpusGenerationStore._commit`, `SqlObservationStore._commit`), so the store is
correct even when a caller uses it directly, as the PostgreSQL probe does.

## Migrations

| Version | File | Content |
|---|---|---|
| 005 | `005_corpus_generation.sql` | generation identity, source rows, manifest digest |
| 006 | `006_model_snapshots.sql` | snapshot identity, digests, payload, retention state, provenance class |
| 007 | `007_market_observations.sql` | canonical bar observations with revision and dedup keys |

001–004 are byte-identical to their frozen state. 003 stays PostgreSQL-only
(`postgresql_only: true`) because pgvector is a PostgreSQL extension. 005–007 are
portable and run on SQLite and PostgreSQL.

No migration is applied by import or by application startup. `tests/test_forge_private_staging_durability.py`
asserts that importing the application and starting it leave an empty database
empty.

## Degraded behaviour

When the database is reachable but the schema is behind, the composition reports
`schema=BEHIND`, uses `UnavailablePersistenceGateway`, and every protected request
answers a sealed 503. It never falls back to in-memory sessions. `readiness()`
states the same fact, and the browser shows it on the System screen.
