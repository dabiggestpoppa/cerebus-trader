# Snapshot persistence and historical resolution (§7)

## The defect

`MaterializedSnapshotProvider.read()` returned the latest snapshot for any
request, including a request that named an earlier cutoff. `GET /forge/v1/models/{id}/snapshot`
walked every instrument and returned the first snapshot whose `model_id` matched,
so a request could receive another instrument's state.

## The correction

`GovernedSnapshotStore.resolve()` is the only read path:

```
resolve(instrument_id, model_id, model_version, snapshot_id, as_of, historical)
```

It reads through `self.store.latest(...)` for the current view and
`self.store.at(...)` for an explicit cutoff. One code is returned:

| Code | Meaning | HTTP |
|---|---|---|
| `FOUND` | the requested snapshot | 200 |
| `NO_SNAPSHOT_FOR_INSTRUMENT` | no snapshot exists for that instrument | 404 |
| `UNKNOWN_SNAPSHOT_ID` | the named snapshot id does not exist | 404 |
| `INSTRUMENT_MISMATCH` | the snapshot belongs to another instrument | 404 |
| `MODEL_MISMATCH` | the snapshot belongs to another model | 404 |
| `MODEL_VERSION_MISMATCH` | another model version | 404 |
| `LAYER_MISMATCH` | another layer | 404 |
| `FUTURE_SNAPSHOT` | the cutoff is after the snapshot | 404 |
| `HISTORICAL_UNAVAILABLE` | history exists but not at that cutoff | 404 |

There is no fallback. A `FOUND` is never produced by a different instrument, a
different model version, a newer snapshot, or the first entry of a list.

## The HTTP contract

`GET /forge/v1/models/{model_id}/snapshot?instrument_id=&as_of=&snapshot_id=&model_version=`

* `instrument_id` is explicit. Omitted is not "any instrument".
* `as_of` selects a historical checkpoint. The response carries
  `resolution`, `requested_as_of` and the snapshot.
* A refusal is `404` with code `SNAPSHOT_UNAVAILABLE` and the resolution code as
  detail.

## Observed in the rehearsal

| Request | Result |
|---|---|
| `instrument_id=XAUUSD&as_of=2026-12-08T18:00:00Z` | `200`, `resolution=FOUND`, snapshot `...@V1:62a492933bf94695`, digest `sha256:5e607f…` |
| same instrument, cutoff before the first snapshot | `404`, `HISTORICAL_UNAVAILABLE` |
| `instrument_id=SPX` (no snapshot at all) | `404`, `NO_SNAPSHOT_FOR_INSTRUMENT` |
| after a process restart, same cutoff | `200`, same `snapshot_id`, same digest |

## Persistence

`SqlGovernedSnapshotStore` writes one row per snapshot identity into
`forge_model_snapshots`. Publishing is idempotent for an identical digest and
raises `SnapshotIdentityConflict` when the same `snapshot_id` arrives with a
different digest. Retention is reconciled across the indexes, so an evicted row
disappears from every read path at once.

## Limitation kept

`structural_levels` is still empty, because no coordinate-projection calibration
input exists in this repository. The snapshot names that limitation; it does not
invent a level.
