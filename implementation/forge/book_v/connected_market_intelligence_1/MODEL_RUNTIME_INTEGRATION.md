# MODEL_RUNTIME_INTEGRATION.md

**BA-53 §7 — Model Runtime Connection**
**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`

## 1. Minimum materialized models

No proprietary CEREBUS model is materialized in this offline build. The feed reports:

- `active_model`: `None` (not encoded — not invented)
- `directional_bias`: `{ side: None, basis: "MODEL_NOT_ENCODED", source: "not_encoded" }`
- `structural_levels`: `()` (empty)
- `setup_eligibility`: `None`

This is honest "not encoded" rather than an unofficial browser-calculated bias or fabricated model statistics.

## 2. Separation preserved

| Layer | Status in this build |
|---|---|
| Raw market observations | Canonical III.1 bars via ingestion path |
| Derived measurements | Freshness, session state, structures (computed in feed) |
| Canonical model state | Not materialized (None) |
| Research statistics | Not produced (no research ingestion) |
| Governed setup eligibility | None reported |
| Executable trading authorization | None (no trading surface) |

No new trading strategies invented. Separation between raw observations, derived measurements, canonical model state, research statistics, governed setup eligibility, and executable trading authorization is preserved.

## 3. Connection mechanism

The intelligence composition layer (`AskCerebusApplication` over `AskDependencies`) connects retrieval → context → gateway → validator → presentation. Market data is consumed through the governed HTTP surface, not by bypassing validation.

## 4. BA-54 handoff

If proprietary CEREBUS models require additional materialization or research ingestion, that is returned as the BA-54 canonical research handoff. This build does not materialize models.

## 5. NVIDIA free endpoint

The NVIDIA free endpoint must not receive proprietary model data or protected research. No additional live LLM inference is authorized by this build.
