# PostgreSQL lane (§5, §16)

Host: PostgreSQL 16 at `127.0.0.1:5432`, database `postgres`.
`pg_available_extensions` contains no `vector` row; only `plpgsql` and
`adminpack` are installed.

## Lane 1 — the full migration chain: BLOCKED, named

```
compatibility_before=BEHIND
error=PersistenceUnavailable
exit code 3
```

Cause: migration 003 opens with `CREATE EXTENSION IF NOT EXISTS vector`. Without
the pgvector package that statement raises `NotSupportedError`, and the runner
reports `PersistenceUnavailable`. This is the intended behaviour of a migration
that declares `postgresql_only: true`: it fails loudly instead of forking the
schema for one environment.

Disposition: `BLOCKED_PGVECTOR_UNAVAILABLE`. Not fixed by editing the migration,
not fixed by skipping 003, not fixed by a SQLite-only schema claim. The operator
lane is: install the pgvector package on the PostgreSQL server, then apply the
chain and re-run this rehearsal unchanged.

## Lane 2 — the BA-55 migrations and stores on real PostgreSQL: PASS

`scripts/ba55_postgres_probe.py` creates a disposable database, applies the
portable statements 001, 002, 004, 005, 006, 007, then exercises the real stores.
It drops the database at the end. No operator database was touched.

| Check | Result |
|---|---|
| full chain is blocked only by the pgvector dependency | PASS (`pgvector_available=false`) |
| `forge_users`, `forge_sessions` present | PASS |
| `forge_corpus_generations`, `forge_corpus_sources` present | PASS |
| `forge_model_snapshots`, `forge_market_observations` present | PASS |
| a durable session authenticates on PostgreSQL | PASS |
| a revoked session is refused on PostgreSQL | PASS |
| a snapshot is readable from a new connection | PASS (same digest) |
| a corpus generation persists | PASS (`NEW`, `latest()` returns it) |
| an observation persists and a replay is deduplicated | PASS (`APPLIED`, then `DEDUPLICATED`) |

Twelve of twelve checks pass. Tables created:

```
artifacts, canonical_objects, canonical_references, external_identity_links,
forge_audit_events, forge_corpus_generations, forge_corpus_sources,
forge_market_observations, forge_model_snapshots, forge_schema_migrations,
forge_sessions, forge_users, provenance_edges
```

Receipt: `POSTGRES_ACCEPTANCE_PROBE.json`.

## What this proves and what it does not

It proves that the BA-55 DDL, the identity gateway, the snapshot store, the
corpus-generation store and the observation store all work on real PostgreSQL,
across a new connection.

It does not prove a full end-to-end application run on PostgreSQL, because that
run needs migration 003, which needs pgvector. That is the single reason the
verdict is `PRIVATE_STAGING_PARTIAL_NAMED_DEPENDENCIES` rather than
`PRIVATE_STAGING_DURABLE_AND_LOCALLY_QUALIFIED`.
