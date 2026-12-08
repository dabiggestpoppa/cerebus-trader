# MARKET_INTELLIGENCE_INTEGRATION.md

**BA-54 §9 — Model outputs connected to market intelligence**
Repository: `dabiggestpoppa/cerebus-trader` · Branch: `forge`

## 1. Before and after

| Field | BA-53 | BA-54 |
|---|---|---|
| `active_model` | always `None` (`MODEL_NOT_ENCODED`) | `XAU.GAME.L1_L2_L3.V1@V1` when the runtime produced a snapshot |
| `directional_bias` | `{side: None, basis: "MODEL_NOT_ENCODED"}` | the runtime's `DirectionBias` plus the measured range direction, with its source |
| `structural_levels` | `()` | the runtime's `TypedLevel` list (empty when no coordinate projection was applied) |
| `setup_eligibility` | `None` | the snapshot's eligibility status (`SETUP_ELIGIBILITY_NOT_EVALUATED` at this HEAD) |
| `evidence_available` | true whenever bars existed | true only when a materialized snapshot exists |
| new: `model_snapshot` | — | the full governed snapshot, digest-stamped |
| new: `qualification` | — | nine separate qualification axes |
| new: `data_source` | — | `SYNTHETIC_FIXTURE` / `RECORDED_REPLAY` / `LIVE_PROVIDER` |
| new: `session_basis` | — | why session membership is or is not resolved |

## 2. Where the calculation happens

`app/forge/service/market_feed.py → _maybe_materialize()` runs after a successful
ingestion and calls `XauGameMaterializer.materialize(...)` from the same module
used by the acceptance tests. The feed stores the result in the shared
`GovernedSnapshotStore` and in `_snapshots[instrument]`.

The feed computes **no** trading quantity. `_directional_bias()`,
`_structural_levels()` and `_setup_eligibility()` read the snapshot; when there is
no snapshot they return honest unavailable forms.

Boundary reasons are recorded, never swallowed:

```json
"_materialization": {
  "status": "MATERIALIZED" | "NO_BARS" | "UNAVAILABLE" | "REFUSED" | "NOT_MATERIALIZABLE",
  "reason": "..."
}
```

## 3. Published fields (§9 checklist)

| Required field | Source in the payload |
|---|---|
| Model identity | `active_model`, `model_snapshot.model_id` |
| Model version | `model_snapshot.model_version` (exact, no "latest") |
| Layer | `model_snapshot.layer` |
| Instrument | `model_snapshot.instrument_id` |
| As-of timestamp | `model_snapshot.as_of` |
| Active structural state | `model_snapshot.model_state` + `sub_states` |
| Directional state | `model_snapshot.directional_state` |
| Active anchors | `model_snapshot.seed` (the Asian seed range: high/low/mid/size/direction/window digest) |
| Structural levels | `model_snapshot.structural_levels` |
| Relevant research references | `model_snapshot.evidence_refs` |
| Setup eligibility | `model_snapshot.setup_eligibility` |
| Limitations | `model_snapshot.limitations` |
| Data provenance | `model_snapshot.source_provenance`, `input_digest`, `data_source` |
| Freshness | `freshness` + `qualification.freshness` |

Every one of these is produced by `app.forge.model_runtime`, not by the service
layer.

## 4. Unsupported states stay unsupported

| Instrument | What the surface reports |
|---|---|
| SPX | `state = NOT_CONFIGURED`, `reason = instrument_not_registered`, `active_model = null` |
| ETHUSD | same |
| EURUSD | `state = NOT_CONFIGURED` (no feed registered) and `active_model = null`; the three EUR runtimes are registered and listed on `/forge/v1/models` but not materialized |

## 5. HTTP contract changes

`GET /forge/v1/markets/{instrument}` gained five optional fields
(`data_source`, `session_basis`, `qualification`, `model_snapshot`,
`materialization`). `monthly_structure` now reports the M1 series.

All previously published fields keep their names and shapes, so the BA-53
consumer contract remains valid.

## 6. Proof

* `test_offline_replay_feed_opens_no_provider_and_never_qualifies` — after 240
  ingested bars: `active_model == "XAU.GAME.L1_L2_L3.V1@V1"`,
  `model_snapshot` present, `state == CONFIGURED_NOT_QUALIFIED`.
* `test_ask_snapshot_provider_shares_the_market_snapshot` — the HTTP market view
  and the Ask snapshot context resolve to the same `snapshot_id` and
  `snapshot_digest`.
