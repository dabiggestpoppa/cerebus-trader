# Private-staging rehearsal (§16)

Command:

```
PYTHONPATH=. python scripts/ba55_rehearsal.py --sqlite-db <disposable file> \
    --evidence-dir implementation/forge/book_v/private_deployment_qualification_1
```

Engine: portable schema on a disposable SQLite database, because this host's
PostgreSQL lacks pgvector (see `POSTGRESQL_LANE.md`). Application profile:
`PRIVATE_STAGING`. Nothing external was contacted.

## Steps, as executed

| # | Step | Observed |
|---|---|---|
| 1 | create a disposable database | `cerebus_ba55.db`, fresh, deleted before use |
| 2 | apply migrations explicitly | `BEHIND → APPLIED → OK`, exit code 1 |
| 3 | provision the operator | one user, one session, token written to an owner-only file |
| 4 | start the application | `PRIVATE_STAGING`, loopback port, `readiness` `200 READY` |
| 5 | authenticate and use four surfaces | `/ask`, `/markets`, `/models`, `/research` all `200` |
| 6 | publish a fixture snapshot through the materializer | `XAU.GAME.L1_L2_L3.V1@V1:62a492933bf94695`, digest `sha256:5e607f…` |
| 7 | answer a historical question | `200`, `resolution=FOUND` |
| 8 | ask before the first snapshot | `404`, `HISTORICAL_UNAVAILABLE` |
| 9 | ask for an instrument with no snapshot | `404`, `NO_SNAPSHOT_FOR_INSTRUMENT` |
| 10 | request a protected surface without a credential | `401` |
| 11 | restart the application | same `snapshot_id`, same digest, session still `200` |
| 12 | revoke the session | all five protected paths `401` |
| 13 | restart again | all five still `401` |
| 14 | logical backup and restore into a second database | digest match, revocation present, generation present |
| 15 | report readiness | `READY`, six dependencies |
| 16 | drop the rehearsal database | `True` |

## Verdicts

All fifteen named verdicts passed:

```
PASS migrations_applied_explicitly
PASS readiness_reports_ready
PASS readiness_after_restart_ready
PASS four_surfaces_authenticated
PASS historical_snapshot_resolved
PASS earlier_cutoff_refused
PASS absent_instrument_not_substituted
PASS unauthenticated_request_refused
PASS snapshot_survives_restart
PASS session_survives_restart
PASS revocation_closes_all_surfaces
PASS revocation_survives_restart
PASS backup_restore_preserves_snapshot
PASS backup_restore_preserves_revocation
PASS backup_restore_preserves_generation
```

## Readiness payload

```json
{
  "status": "READY",
  "profile": "PRIVATE_STAGING",
  "dependencies": {
    "authentication": {"status": "READY", "source": "sqlite", "dev_operator": false},
    "corpus":         {"status": "READY", "mode": "CANONICAL_LOCAL_RESEARCH",
                       "generation": "CGEN.384739e9035f87b1d45718ab",
                       "durable_generation_record": true},
    "inference":      {"status": "READY", "mode": "DETERMINISTIC_LOCAL",
                       "external_network_permitted": false},
    "observations":   {"status": "READY", "durable": true},
    "persistence":    {"status": "READY", "durable": true, "schema": "OK"},
    "snapshots":      {"status": "READY", "durable": true}
  }
}
```

`source` reports the engine in force. During the first qualification run the value
was the string `postgresql` while the engine was SQLite. That false label was
found in review, corrected, and the assertion now demands the truthful value. The
engine of this run is also recorded as `database.engine = "sqlite"` in the
receipt.

## Two defects this rehearsal found

1. **Revocation was lost on restart.** The SQL gateway does not commit by itself
   and the composition never committed, so the revoked-at timestamp vanished with
   the process. Fixed with `AutoCommitPersistenceGateway` and per-store commit
   boundaries; the re-run returns `401` on every surface after the second restart.
2. **The corpus generation was not persisted.** The generation was rebuilt in
   memory each start, so `corpus_generation_restored` was `null` after restore.
   Fixed with `SqlCorpusGenerationStore`; the re-run restores
   `CGEN.384739e9035f87b1d45718ab` with all ten sources.

The receipts in this directory are from the fixed run.
