# BA55_PERSISTENCE_AND_DEPLOYMENT_HANDOFF.md

**BA-54 §14 — Durable deployment preparation**
Repository: `dabiggestpoppa/cerebus-trader` · Branch: `forge`

## 1. What exists today

| Adapter | Location | Use |
|---|---|---|
| `InMemoryPersistenceGateway` | `app/forge/persistence/memory.py` | the composition used by `build_app_composition()` |
| `SqlAlchemyPersistenceGateway` | `app/forge/persistence/sql/gateway.py` | durable SQL backend; already used for the audit ledger when `audit_durable` is enabled |
| Migration registry | `app/forge/persistence/sql/migrations/` | migrations 001–004; **never applied as a side effect of import or startup** |

The application currently runs entirely on the in-memory gateway. That is correct
for local operation and is the reason a process restart loses the development
session (BA-53 behaviour, deliberately preserved).

## 2. What must become durable for a private deployment

| Data | Current holder | Durable requirement |
|---|---|---|
| Operator identity and sessions | `InMemoryPersistenceGateway` | users + sessions tables; **must** be durable so revocation survives restart |
| Canonical research generation | rebuilt from `corpus/canonical` at startup | either rebuild deterministically at boot (recommended: the source digests are stable) **or** persist the compiled records |
| Published model registry | the frozen III.3 registry (code) | no persistence needed — it is code, not data |
| Materialized snapshots | `GovernedSnapshotStore` (in-memory) | `HistoricalRequest` support requires persisting snapshots by `snapshot_id` with `output_hash` and `snapshot_digest` |
| Authorized market observations | nothing (replay only) | canonical bars need a durable store before any historical replay is possible |
| Operational audit records | observability seam (optional) | already supported by the durable audit ledger |

## 3. Minimum migration path

1. **No new migration is required for the registry or the model runtime.** They are
   code and deterministic inputs.
2. Point `build_app_composition()` at a `SqlAlchemyPersistenceGateway`; the
   authentication service already takes the port, so sessions become durable with
   no code change inside `ForgeAuthenticationService`.
3. Add one table for snapshots keyed by `snapshot_id`, storing
   `instrument_id`, `model_id`, `model_version`, `as_of`, `output_hash`,
   `snapshot_digest` and the serialized payload (`ModelSnapshot.to_dict()` is already
   JSON-safe).
4. Apply migrations explicitly, as the operator does today:
   `python -m app.forge.persistence.sql.migrate --apply` (existing entry point; not
   executed by this build).

## 4. What this build did NOT do

* No production migration.
* No change to `docker-compose.yml`, `Dockerfile` or any deployment manifest.
* No public deployment.
* No durable write to any operator data source.

## 5. Known gaps handed to BA-55

| Gap | Effect |
|---|---|
| Snapshots are in-memory only | a restart loses materialized state; a `HISTORICAL` Ask question cannot be answered from a prior snapshot |
| Query plans carry no instrument id | the Ask snapshot resolver uses the single materialized instrument (`ASK_INTELLIGENCE_INTEGRATION.md` §6) |
| No session calendar registrations | session membership reports `NO_CANONICAL_SESSION_DEFINITION` (`BA53_RECONCILIATION.md` §E) |
| No coordinate-projection calibration input | `structural_levels` is empty and the snapshot names the limitation |
| Only XAUUSD has a materializable model | EURUSD needs calibration tables ingested; SPX/ETHUSD need an operator source contract |
| No historical bar archive | replay runs on the deterministic fixture series only |

## 6. Deployment readiness verdict

The compose-to-SQL step is small and mechanical (item 2 above). It is **not**
performed here because it is an operator-scoped production decision, and because
doing it without an authorized data source would create durable state with nothing
authorized to put in it.
