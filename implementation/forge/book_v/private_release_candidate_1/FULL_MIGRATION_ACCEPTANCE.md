# Full PostgreSQL migration acceptance

## Migration chain

Seven migrations, ordered, immutable, forward-only, under
`app/forge/persistence/sql/`:

| Version | Identity | Dialect |
|---|---|---|
| 001 | `001_initial_schema` | portable (PostgreSQL + SQLite) |
| 002 | `002_identity_session` | portable |
| 003 | `003_vector_projection` | **postgresql_only** (requires pgvector `CREATE EXTENSION vector`) |
| 004 | `004_audit_ledger` | portable |
| 005 | `005_corpus_generation` | portable |
| 006 | `006_model_snapshots` | portable |
| 007 | `007_market_observations` | portable |

Migration 003 is the frozen G-D1 environment: on a server without pgvector it
fails loudly instead of silently forking the schema. Migration 003 is not
bypassed.

## Execution

Migrations are applied **explicitly only** — never as a side effect of import or
startup:

* CLI: `python -m app.forge.persistence.sql.migrate --apply --url <url>`
  (exit 0 = current/OK, 1 = applied, 2 = behind/incompatible, 3 = backend error)
* CI `postgres` job: migration step added before the test suite, using
  `FORGE_DATABASE_URL` against the `pgvector/pgvector:pg16` service.

## Acceptance checks (design; portable-schema proof executed locally)

* PostgreSQL major version == 16 (CI asserts server, pg_dump, pg_restore all 16).
* pgvector available (CI service image `pgvector/pgvector:pg16`).
* Extension compatibility (003 `CREATE EXTENSION IF NOT EXISTS vector`).
* Complete schema (001–007 all applied; `check_compatibility() == "OK"`).
* Migration identity and order (001–007 in order, no collisions).
* Repeat invocation (second `apply_migrations()` returns `CURRENT`, no-op).
* Upgrade from migration 004 (chain continues 005–007).
* Durable corpus generation (005 `forge_corpus_generations` / `forge_corpus_sources`).
* Durable identity and sessions (002 `forge_users` / `forge_sessions`).
* Snapshot persistence (006 `forge_model_snapshots`).
* Observation persistence (007 `forge_market_observations`).
* Backup and restoration (durable rows survive logical backup/restore; proven on
  portable schema in BA-55 `BACKUP_RESTORE_RECEIPT.json`).

## Not executed on this host

Apply against a fresh disposable PostgreSQL 16 + pgvector database. Blocked:
no PostgreSQL server and no pgvector extension on this build host. Migration 003
fails loudly here by design (expected), so the full real-PG application run is
deferred to the hosted container acceptance lane.
