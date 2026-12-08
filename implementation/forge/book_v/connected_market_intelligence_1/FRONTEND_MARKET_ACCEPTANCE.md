# FRONTEND_MARKET_ACCEPTANCE.md

**BA-53 §6 — Actual Frontend Market Integration**
**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**URL:** `http://127.0.0.1:8000/cerebus`

## 1. Markets screen (`/cerebus` → Markets tab)

For each instrument (XAUUSD, SPX, ETHUSD), the dashboard renders only fields the connected backend authorizes:

| Field | Source | Honest fallback |
|---|---|---|
| Authorized price | `last_price` from `/markets/{instrument}` | `—` |
| Feed type | `feed_type` (M5/H1) | `—` |
| Provider identity | `provider` | `—` |
| Last observation timestamp | `last_observation` | `—` |
| Freshness | `freshness` (FRESH/STALE/FORMING/NO_OBSERVATION) | `NO_OBSERVATION` |
| Session state | `session_state` (OPEN/CLOSED) | `—` |
| Daily structure | `daily_structure` | `{bars: 0, span: "NO_DATA"}` |
| Weekly structure | `weekly_structure` | `{bars: 0, span: "NO_DATA"}` |
| Monthly structure | `monthly_structure` | `{bars: 0, span: "NO_DATA"}` |
| Active model | `active_model` | `not encoded` |
| Directional bias | `directional_bias` (model output only) | `none (not_encoded)` |
| Structural levels | `structural_levels` | none |
| Setup eligibility | `setup_eligibility` | `—` |
| Evidence availability | `evidence_available` | `no` |

## 2. Fixture labeling (honest, explicit)

- Recorded fixtures: labeled `RECORDED FIXTURE`
- Synthetic fixtures: labeled `SYNTHETIC FIXTURE`
- No fixture satisfies an evidence check; fixtures exist only for offline demonstration.
- Live data: no label (actual authorized feed).

## 3. Interactive price chart

Canvas chart rendered from actual authorized bar data (`/markets/{instrument}/bars?timeframe=M5`) when the instrument state is READY. Historical / delayed / real-time are distinguished by freshness and feed type. When no data is available, no chart is drawn (no fabricated prices).

## 4. What is NOT done in browser JavaScript

- No directional bias calculated in browser JS (bias comes only from model output).
- No fabricated model statistics.
- No synthetic bars to fill gaps.
- No forming bar reported as final.
- No credentials stored in browser storage (memory-only token; sessionStorage/localStorage never used).

## 5. Unavailable states

Instruments with no configured feed render `NOT_CONFIGURED` / `UNAVAILABLE` honestly (SPX, ETHUSD offline pending operator data access).
