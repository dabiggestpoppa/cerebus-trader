# Application lifecycle acceptance

## Requirement

Importing application modules must not unexpectedly connect to an operator
database. Application startup initializes its authorized dependencies. Migrations
remain explicitly invoked. Missing or incompatible schema produces a bounded
unavailable state. No default fallback to in-memory authentication. Shutdown
closes database resources. Multiple application instances remain isolated.
Tests can inject their intended composition explicitly.

## What changed

`app/main.py`:

* `_attach_connected_surfaces()` is idempotent (`forge_surfaces_attached` flag)
  and runs on FastAPI startup, **not** at module import. Importing `app.main`
  does not open a database connection (verified: `import app.main` with
  `FORGE_DATABASE_URL` set to an unreachable PostgreSQL URL prints "import OK").
* Startup builds the single `AppComposition` and its durable dependencies, then
  attaches the Ask, Markets, Models and Research surfaces over that one authority.
* Shutdown closes `composition.database` and clears `forge_composition`,
  `forge_profile` and `forge_surfaces_attached` so a subsequent startup rebuilds
  from scratch — no stale composition, no duplicate routes, no duplicate
  operators.
* Multiple `TestClient` contexts on the same app object: each startup rebuilds
  the composition; routes are included only once per app lifecycle (idempotent
  guard).

`app/forge/service/app_composition.py` (`build_app_composition`):

* A configured but unready database (`SCHEMA_BEHIND`, `SCHEMA_INCOMPATIBLE`,
  `UNAVAILABLE`) disables development-operator provisioning, so `build_bundle`
  never calls `gateway.create_user()` on an `UnavailablePersistenceGateway`.
  Startup does not crash; readiness reports `DEGRADED` with `persistence.status`
  set to the actual status. Authentication fails closed — there is no in-memory
  authentication fallback for a durable-required profile.
* Missing or incompatible schema produces `SCHEMA_BEHIND` /
  `SCHEMA_INCOMPATIBLE` degraded readiness, never an automatic migration and
  never a serving crash.
* Tests can inject `database`, `store`, `snapshots`, `profile`, `corpus_mode`,
  `feed_mode`, `clock`, `database_url`, and `environ` explicitly into
  `build_app_composition`.

## Contracts preserved

All route contracts and authentication requirements preserved:
`/forge/v1/health`, `/ready`, `/meta`, `/ask`, `/ask/readiness`,
`/ask/session/verify`, `/markets`, `/markets/{instrument}`,
`/markets/{instrument}/bars`, `/markets/readiness`, `/models`,
`/models/readiness`, `/models/{model_id}`, `/models/{model_id}/snapshot`,
`/research`, `/research/statistics`, `/research/{evidence_id}`,
`/application/readiness`, `/application/profile`, `/session/revoke`.
No public data routes (`/objects`, `/artifacts`, `/sql`, `/corpus`).

## Verified locally

Full local regression: 3,195 passed / 34 skipped / 6 failed (6 pre-existing
frozen-manifest failures, unchanged). `TestStartupAndReadiness`,
`TestForgeLifecycle`, `TestSqlConcurrency` pass.

Not executed on this host: startup against a real PostgreSQL 16 server with
migrations applied (no PostgreSQL server available).
