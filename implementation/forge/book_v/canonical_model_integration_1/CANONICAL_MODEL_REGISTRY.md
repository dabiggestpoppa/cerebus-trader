# CANONICAL_MODEL_REGISTRY.md

**BA-54 §2 — Canonical model inventory and lifecycle classification**
Repository: `dabiggestpoppa/cerebus-trader` · Branch: `forge`

## 1. Method

The inventory is generated from two authorities, not from names:

1. the **frozen III.3 registry** — `app/forge/model_runtime/registry.py`
   (exact `model_id` + `model_version`, no `latest()`, fail-closed resolution);
2. the **canonical model cards on disk** — `corpus/canonical/models/*.md`.

A model is listed as `runtime_available` only when the registry resolves its
exact key. A card is never promoted because its name appears somewhere.

Surface: `GET /forge/v1/models` (authenticated, `corpus.read.member`).

## 2. Registered inventory at this HEAD (8 entries, 7 families)

| model_id | version | Layer | Market scope | Card | Runtime | Materializable |
|---|---|---|---|---|---|---|
| `EUR.DAILY.NEWS_REKEY.V1` | `PHASE1` | L1 | EURUSD | `EUR_DAILY_NEWS_REKEY_MODEL_CARD_V1.md` | yes | no |
| `EUR.WEEKLY.V1_1` | `V1_1` | L2 | EURUSD | `EUR_WEEKLY_ENGINE_MODEL_CARD_V1.md` | yes | no |
| `EUR.HIGHER_ORDER.V1` | `V1` | L3 | EURUSD | `EUR_HIGHER_ORDER_MODEL_CARD_V1.md` | yes | no |
| `XAU.GAME.L1_L2_L3.V1` | `V1` | CROSS_LAYER | XAUUSD | `XAU_GAME_L1_L2_L3_MODEL_CARD_V1.md` | yes | **YES** |
| `BTC.TRACKER.DWM.V1` | `V1` | CROSS_LAYER | BTCUSD | `BTC_DAILY_WEEKLY_MONTHLY_TRACKER_MODEL_CARD_V1.md` | yes | no |
| `CROSSASSET.FIB.RANGE_BIRTH.V1` | `R15` | CROSS_LAYER | cross-asset | `FIB_RANGE_BIRTH_MODEL_CARD_V1.md` | yes | no |
| `JPY.CARRY_GAME.L1_L3.V1` | `V1` | CROSS_LAYER | USDJPY, AUDJPY, EURJPY | `JPY_CARRY_GAME_MODEL_CARD_V1.md` | yes | no |
| `JPY.CARRY_GAME.L1_L3.V1` | `DT_12_4PM` | CROSS_LAYER | USDJPY, AUDJPY, EURJPY | same card | historical generation: registered, resolvable, **never dispatched** | no |

## 3. Lifecycle classification (§2 taxonomy applied)

| Class | Members |
|---|---|
| **1. Executable and verified** | `XAU.GAME.L1_L2_L3.V1@V1` — materialized over canonical bars through `app.forge.model_runtime` and covered by acceptance tests |
| 2. Encoded but unbound | `EUR.DAILY.NEWS_REKEY.V1@PHASE1`, `EUR.WEEKLY.V1_1@V1_1`, `EUR.HIGHER_ORDER.V1@V1`, `BTC.TRACKER.DWM.V1@V1`, `CROSSASSET.FIB.RANGE_BIRTH.V1@R15`, `JPY.CARRY_GAME.L1_L3.V1@V1` — runtime exists and resolves, but no measurement bundle is composed for them in this build because the required calibration/session inputs are not ingested |
| 3. Formally specified but not executable | none newly identified |
| 4. Research-only | `EV.XAU.PROMOTION.120_132.V1` (N=25, `RESEARCH_FLAG_SMALL_N`) and `EV.FIB.R11.ANCHOR_OVERGEN.V1` (negative evidence) remain research statements, not model authority |
| 5. Historical or superseded | `JPY.CARRY_GAME.L1_L3.V1@DT_12_4PM` — registered historical generation; a pinned request resolves to it and refuses rather than substituting current rules |
| 6. Candidate | `EV.EUR.DAILY.NEWS_AUC.V1` (claim `CL.EUR.DAILY.NEWS_INCREMENT`, status `CANDIDATE`) |
| 7. **Missing source** | Asian/London standalone range specifications; monthly first-three-day range research; per-instrument session definitions; coordinate-projection calibration tables |
| 8. **Unsupported** | SPX and ETHUSD: no canonical model card and no registered runtime in this repository |

## 4. Priority-instrument status

| Instrument | Model | State |
|---|---|---|
| XAUUSD | `XAU.GAME.L1_L2_L3.V1@V1` | Materialized over canonical bars; feed unqualified (fixture only) |
| SPX | none | No canonical model card, no runtime, no confirmed provider symbol/licence → explicit blocker |
| ETHUSD | none | Same; no perpetual/spot substitution is performed |
| EURUSD | three registered families | Runtime resolves; measurement bundle not composed in this build |

## 5. Model selection rationale (§6)

`XAU.GAME.L1_L2_L3.V1@V1` was chosen on evidence, not familiarity:

1. a frozen canonical model card exists in this repository;
2. the III.3 runtime is registered and resolves by exact key;
3. **two** source-backed evidence cards exist with stated sample sizes;
4. the measurement it requires at minimum — the Asian seed range — is producible
   by III.2 `measure_range` from normalized bars with **no** calibration table.

The EUR families each need a calibration binding (`CALIBRATION_REGISTRY`) whose
tables are not ingested, so they cannot be materialized without inventing inputs.
