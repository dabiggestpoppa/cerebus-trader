# Migration operations (§5)

## The one entry point

```
python -m app.forge.persistence.sql.migrate --apply   --url <URL>
python -m app.forge.persistence.sql.migrate --check   --url <URL>
python -m app.forge.persistence.sql.migrate --status  --url <URL>
```

Exit codes: `0` current, `1` applied, `2` behind, `3` error.

Observed on the rehearsal database:

```
compatibility_before=BEHIND
outcome=APPLIED compatibility_after=OK
exit code 1
```

The second run of `--check` returns `0`. The ledger `forge_schema_migrations`
holds one row per applied version with its identity and timestamp.

## Discipline

* **No import side effect.** Importing `app.forge.persistence.sql.migrate` or
  `app.main` applies nothing. The tests start the application against an empty
  database and then assert the database is still empty.
* **No startup side effect.** `DatabaseRuntime.connect()` reports
  `SCHEMA_BEHIND` and stops. It does not repair itself.
* **Explicit operator action.** The application refuses to serve protected
  surfaces until the operator applies the migrations.
* **Disposable targets only.** Every rehearsal database is created for the run and
  dropped at the end (`rehearsal database dropped: True`). No operator database
  was touched.
* **Forward only.** 001–004 are unchanged; 005–007 are additive.
* **No fork.** Migration 003 declares `postgresql_only` and requires pgvector.
  When pgvector is absent the migration fails loudly. The response was to record a
  blocked lane, not to produce a different schema for one environment.

## PostgreSQL lane

On this host `pg_available_extensions` has no `vector` row, so `CREATE EXTENSION IF NOT EXISTS vector`
raises `NotSupportedError`, which the runner reports as
`PersistenceUnavailable`. The full chain is therefore `BLOCKED_PGVECTOR_UNAVAILABLE`
on this host. See `POSTGRESQL_LANE.md` for the separate proof that 005–007 and the
durable stores work on real PostgreSQL.
