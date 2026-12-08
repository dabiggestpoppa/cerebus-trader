# MATERIALIZED_MODEL_ACCEPTANCE.md

**BA-54 §6, §8 — First real model materialization and replay acceptance**
Repository: `dabiggestpoppa/cerebus-trader` · Branch: `forge`

## 1. Selected model

```
model_id      XAU.GAME.L1_L2_L3.V1
model_version V1
layer         CROSS_LAYER
instrument    XAUUSD
runtime       app.forge.model_runtime.xau_game.evaluate
              (MODEL_RUNTIME_V1)
measurements  app.forge.measurements.measure_range (MEASUREMENT_ENGINE_V1)
```

Selection rationale is in `CANONICAL_MODEL_REGISTRY.md` §5.

## 2. The pipeline that actually runs

`app/forge/service/model_materialization.py → XauGameMaterializer.materialize()`

```
canonical bars
  → closed-bar filter   (Finality.FINAL AND close_time <= cutoff)
  → Asian seed window   (00:00–08:00 America/New_York of the cutoff day,
                         resolved through the clock identity, DST-aware)
  → measure_range(...)  → RangeMeasurement (III.2)
  → XauGameInputs(seed=…)
  → ModelRequest(exact model key, injected clock, asserted versions)
  → xau_game.evaluate(request)  → ModelOutput (III.3, replay-hashed)
  → ModelSnapshot (governed, serialized, digest-stamped)
```

Nothing in this path computes a bias, a level or a setup. The HTTP coordinator and
the browser only *present* what the runtime produced.

## 3. Observed output (deterministic replay window)

Window: 2026-12-07 05:00Z → 17:00Z, M5, deterministic offline replay series
(`seed = 7`, `SYNTHETIC_FIXTURE`).

| Cutoff (Z) | state | sub-states (L3/L2/L1/CONF) | output_hash (12) | seed bars |
|---|---|---|---|---|
| 13:00 | `UNRESOLVED` | UNRESOLVED / UNRESOLVED / ASIAN_SEED / ABSENT | `cadcde428337` | 96 |
| 14:00 | `UNRESOLVED` | idem | `da07cd244deb` | 96 |
| 15:00 | `UNRESOLVED` | idem | `639b3814a7a9` | 96 |
| 16:00 | `UNRESOLVED` | idem | `cd070fc02be4` | 96 |
| 17:00 | `UNRESOLVED` | idem | `f417e05cb74b` | 96 |

`model_state = UNRESOLVED` is the correct canonical result: the XAU runtime
reaches `NODE_DECLARED` / `ROUTE_OPEN` / promotion states only when a `state_node`
or a `route` measurement is supplied, and this build composes neither. Reporting
`UNRESOLVED` is honest; inventing a node would not be.

Observed directional state at these checkpoints:

```json
{
  "model_declares_direction": false,
  "side": null,
  "basis": "MODEL_DECLARES_NONE",
  "measured_range_direction": "<UP|DOWN|FLAT>",
  "measured_direction_source": "RANGE_MEASUREMENT@V1",
  "source": "III.3_MODEL_OUTPUT"
}
```

The measured range direction is a **measurement** of the canonical Asian range. It
is reported as a measurement and never relabelled as a model bias.

## 4. Replay proofs (§8)

| Proof | Method | Result |
|---|---|---|
| Same inputs produce identical outputs | re-run the last checkpoint | `output_hash` and `snapshot_digest` identical — `same_inputs_same_output: true` |
| No future data enters an earlier checkpoint | compare bar counts across checkpoints | non-decreasing: `[96, 96, 96, 96, 96]` for the seed; earlier-cutoff run on a 96-bar set uses 84 bars vs 96 — `input_bar_counts_monotonic: true` |
| No forming candle is treated as final | inject a `NONFINAL` bar with `high = 9999.99` | snapshot digest identical to the all-final run — the bar is excluded |
| Missing inputs produce governed refusals | bars outside the seed window | `MaterializationUnavailable(SEED_MEASUREMENT_UNAVAILABLE)` |
| Non-materializable instrument refuses | `instrument_id="SPX"` | `MaterializationUnavailable(INSTRUMENT_NOT_MATERIALIZABLE)` |
| No new backtest performance statistics | receipt `excluded` list | no win rate, expectancy, RR, profit factor, signal or entry object exists in the snapshot contract |

Receipt: `HISTORICAL_REPLAY_RECEIPT.json`
(`receipt_sha256 = f503f45f2c3e0ce35c00e08ce4e45ad4d5657ab3455b3572ef18782674bd92f4`,
produced by `scripts/ba54_replay_receipt.py`).

## 5. What is explicitly NOT available

`ModelSnapshot.limitations` names each gap for every snapshot:

| Limitation | Meaning |
|---|---|
| `COORDINATE_PROJECTION_NOT_APPLIED` | no `CoordinateProjection` inputs are composed, so `structural_levels == ()`. The model card names quarter-zone and rekey coordinates; the calibration table that projects them is not ingested, and it is not fabricated. |
| `SETUP_ELIGIBILITY_NOT_EVALUATED` | III.5 setup eligibility is not evaluated by this build. `setup_eligibility.eligible` is `null` with `status` naming the limitation. `production_authorization` is `MANUAL_OPERATOR` and confers no trade eligibility. |
| `MODEL_DECLARES_NO_DIRECTION` | the canonical XAU model is not a direction oracle. |

## 6. Historical replay against real market data

**Not performed, and not approximated.** No historical bar archive for XAUUSD (or
any other instrument) is present in this repository. The receipt therefore states
`data_source.kind = "SYNTHETIC_FIXTURE"` and
`data_source.note = "… not market data, not evidence, and it can never satisfy
live-feed qualification"`.

The materialization dependency that blocks a real historical run is exactly one
item: **authorized historical canonical bars**. The pipeline above is already
written against canonical bars, so supplying them requires no code change.

## 7. Reproduction

```bash
PYTHONPATH=. python scripts/ba54_replay_receipt.py
PYTHONPATH=. python -m pytest tests/test_forge_canonical_model_integration.py -q
```
