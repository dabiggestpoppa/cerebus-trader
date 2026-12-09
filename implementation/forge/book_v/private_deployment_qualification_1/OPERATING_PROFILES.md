# Operating profiles (§2)

Four profiles are values, not comments. `app/forge/service/operating_profile.py`
holds `PROFILE_RULES`; the composition reads the rules and refuses what the
profile forbids.

The profile comes from `CEREBUS_PROFILE`. When that variable is absent the legacy
`ENVIRONMENT` mapping applies, so the existing `ENVIRONMENT=prod` compose file
resolves to PRODUCTION and keeps its old behaviour.

## Permissions

| Rule | DEVELOPMENT | PRIVATE_STAGING | PRIVATE_OPERATION | PRODUCTION |
|---|---|---|---|---|
| durable persistence required | no | **yes** | **yes** | **yes** |
| in-memory persistence permitted | yes | no | no | no |
| development operator permitted | yes | no | no | no |
| credential logging permitted | yes | no | no | no |
| canonical corpus required | no | **yes** | **yes** | **yes** |
| synthetic corpus permitted | yes | no | no | no |
| legacy surfaces admitted | yes | no | no | no |
| debug surfaces enabled | yes | no | no | no |
| durable audit required | no | **yes** | **yes** | **yes** |
| external inference permitted | no | no | no | no |
| deployment authorized | no | **yes** | no | no |

Blocked reasons:

* DEVELOPMENT — `local development profile; not a deployment`
* PRIVATE_OPERATION — `BA-55 authorizes configuration and validation only`
* PRODUCTION — `EV-GATE-01`, `EV-GATE-07`, `EV-GATE-09`, `BG-C:BLOCKED`

## How a profile is applied

1. **Persistence.** A private profile never falls back to in-memory
   authentication. When the database is not ready the composition uses
   `UnavailablePersistenceGateway` and reports `DEGRADED`; a request fails with a
   sealed 503 instead of silently serving a non-durable session.
2. **Operator.** Only DEVELOPMENT provisions a development operator and logs its
   credential. A private profile starts with no account at all and refuses every
   login until an operator is provisioned with the CLI.
3. **Corpus.** A private profile requires `CANONICAL_LOCAL_RESEARCH`. A synthetic
   generation is refused.
4. **Legacy surfaces.** `/webhook`, `/state`, `/logs`, `/reconcile` and
   `/screenshot` answer `404` in a private profile. Nothing is deleted, so
   DEVELOPMENT behaviour is unchanged.
5. **Debug.** `/docs`, `/redoc` and `/openapi.json` are enabled in DEVELOPMENT
   only.

## Proof

Reading `GET /forge/v1/application/profile` on the running private-staging
application returns the rule set in force. `tests/test_forge_private_staging_durability.py`
asserts each private profile refuses the development operator, refuses a synthetic
corpus, and reports `deployment_authorized=False` for PRIVATE_OPERATION and
PRODUCTION.
