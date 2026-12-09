# Deployment readiness verdict

## Verdict

**`PRIVATE_STAGING_PARTIAL_NAMED_DEPENDENCIES`**

The application is durable, authenticated, secured and locally qualified on the
portable schema. Three named dependencies prevent the stronger verdict.

| # | Blocked lane | Evidence | Operator action |
|---|---|---|---|
| 1 | full PostgreSQL application run | `POSTGRES_ACCEPTANCE_PROBE.json` → `pgvector_available: false`, `applied: false` | install the pgvector extension on the PostgreSQL server, then apply the chain and re-run `scripts/ba55_rehearsal.py` |
| 2 | container image and compose rehearsal | no container runtime on this host; `CONTAINER_DEPLOYMENT.md` | build the image and run the compose file on a host with Docker |
| 3 | hosted CI at the final SHA | CI host unreachable from this session | push and let CI run; `REGRESSION_AND_GUARDS.md` reports the local result only |

None of the three is a code defect. Each is an environment the build could not
reach.

## What is qualified

| Property | Evidence |
|---|---|
| durable operator, session and revocation | `DURABLE_AUTHENTICATION.md`; revocation survives two restarts |
| durable snapshot identity and digest | `SNAPSHOT_PERSISTENCE_AND_HISTORY.md`; same `snapshot_id` and digest after restart |
| durable corpus generation | restore brings back `CGEN.384739e9035f87b1d45718ab` with ten sources |
| backend and store correctness on PostgreSQL 16 | `POSTGRESQL_LANE.md`, 12/12 checks |
| governed refusals instead of substitution | earlier cutoff, absent instrument, current-market over a fixture |
| security controls installed and effective | `SECURITY_SURFACE.md` |
| browser acceptance, desktop and mobile | `BROWSER_ACCEPTANCE.md`, 27/27 |
| no regression, guards intact | `REGRESSION_AND_GUARDS.md`, 3,196 / 34 / 0 |

## Readiness report, as observed

```json
{
  "status": "READY",
  "profile": "PRIVATE_STAGING",
  "dependencies": {
    "persistence":    {"status": "READY", "durable": true, "schema": "OK"},
    "authentication": {"status": "READY", "source": "sqlite", "dev_operator": false},
    "corpus":         {"status": "READY", "mode": "CANONICAL_LOCAL_RESEARCH",
                       "generation": "CGEN.384739e9035f87b1d45718ab",
                       "durable_generation_record": true},
    "snapshots":      {"status": "READY", "durable": true},
    "observations":   {"status": "READY", "durable": true},
    "inference":      {"status": "READY", "mode": "DETERMINISTIC_LOCAL",
                       "external_network_permitted": false}
  }
}
```

`source` reports the engine in force. During the qualification run this value was
briefly the string `postgresql` while the engine was SQLite; that false label was
found in review, corrected to report the real engine, and the readiness assertion
now demands the truthful value.

## Gates

| Gate | Status | Note |
|---|---|---|
| EV-GATE-01 | **OPEN** | unchanged |
| EV-GATE-07 | **OPEN** | unchanged; no licensed feed was qualified |
| EV-GATE-09 | **OPEN** | unchanged; zero statistics ratified |
| BG-C | **BLOCKED** | unchanged |

PRODUCTION stays blocked by these four. `PRIVATE_STAGING` readiness is **not**
production authorization, and `GET /forge/v1/application/profile` says so:
`deployment_authorized` is `false` and `production_blocked_by` lists the four.

## Named functional gaps that remain

| Gap | Effect |
|---|---|
| no authorized historical bar archive | replay and observation ingestion run on fixtures only |
| no coordinate-projection calibration | `structural_levels` is empty; the snapshot names the limitation |
| only XAUUSD is materializable | six registry families resolve but have no composed measurement bundle |
| no session calendar definitions | session membership reports `NO_CANONICAL_SESSION_DEFINITION` |
| no pgvector on this host | migration 003 and therefore the full PostgreSQL application run |

## Handoff

External hosting, public DNS, TLS termination and the operator's data contract are
BA-56. This build stops at a qualified local private-staging rehearsal with the
three lanes above named.
