# Postgres CI failure — diagnosis and correction

## Symptom

The hosted `postgres` job failed at test collection:

```
ERROR collecting tests/test_forge_canonical_model_integration.py
PersistenceUnavailable: persistence unavailable: schema_behind
Pytest exit code 2.
```

This was a collection-time failure, not a completed PostgreSQL regression with one
failed assertion.

## Root cause

The `postgres` CI job starts a `pgvector/pgvector:pg16` service and exports
`FORGE_DATABASE_URL`, but it never applied migrations 001–007. The database
arrived empty, so `check_compatibility()` returned `BEHIND`.

At FastAPI startup, `app/main.py` runs `_attach_connected_surfaces()` →
`build_app_composition()` → `build_bundle()`. With a `BEHIND` schema,
`DatabaseRuntime.connect()` reports `SCHEMA_BEHIND`, `runtime.gateway()` returns
an `UnavailablePersistenceGateway`, and `build_bundle()` called
`gateway.create_user()` for the development operator — raising
`PersistenceUnavailable("schema_behind")` and aborting collection.

Import itself did **not** connect to the database (verified). The failure occurred
at startup, when the composition touched the database before its schema was ready.

## Correction

1. `app/forge/service/app_composition.py` — when a configured database is not
   ready (`runtime is not None and not durable_ready`), development-operator
   provisioning is disabled so `build_bundle` never calls
   `gateway.create_user()` on an unavailable gateway. Startup no longer crashes
   on a behind/incompatible schema; it reports a bounded degraded state and
   authentication fails closed. No in-memory authentication fallback.

2. `.github/workflows/forge-tests.yml` — added an explicit migration step to the
   `postgres` job, run after the PostgreSQL 16 client/server compatibility
   assertion and before the test suite:

   ```yaml
   - name: Apply FORGE migrations 001-007 explicitly
     run: python -m app.forge.persistence.sql.migrate --apply --url "${FORGE_DATABASE_URL}"
   ```

   Migrations are never applied by import or startup (frozen rule). The operator
   — CI here — applies them explicitly before the application starts so the
   schema is current when the composition checks compatibility.

3. `tests/test_forge_postgres_integration.py` — corrected a stale assertion that
   expected only migrations `[1, 2, 3, 4]`; the chain is now `001–007`, with
   `003` the single `postgresql_only` migration (pgvector).

## What this does not do

Does not disable PostgreSQL tests, suppress migration compatibility checks, or
skip the canonical integration suite. The full suite runs against live PostgreSQL
in CI once migrations are applied.

## Verified locally

Cannot be executed on this host (no PostgreSQL server, no `psql`, no Docker).
The portable-schema path (`sqlite://`) applies migrations 001–007 and reports
`OK`; the migration files are identical for PostgreSQL except `003`, which is
declared `-- FORGE dialect: postgresql` and requires pgvector.
