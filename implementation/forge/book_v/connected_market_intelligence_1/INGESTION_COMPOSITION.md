# INGESTION_COMPOSITION.md

**BA-53 §4 — Connect the Existing Ingestion Path**
**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`

## 1. Composition chain (reused, not rebuilt)

Provider → Capture → Normalization → Instrument identity → Canonical bars → Session and research-day alignment → Data quality → Freshness → Model/runtime consumption → Governed intelligence view → Application.

Each link is existing Book III machinery composed by `app/forge/service/market_feed.py` (service layer, not the III.1 kernel):

| Link | Existing component | Preserved semantics |
|---|---|---|
| Provider | `TwelveDataAdapter`, `KrakenAdapter`, `PolygonAdapter` (registered via `configure_feed`) | Provider identity as provenance only |
| Capture | `CandleRequest` / `CandlePage` over scripted or live transport | Bounded window, no over-fetch |
| Normalization | `normalize_feed` (III.1 kernel) | Canonical Bar with quality flags |
| Instrument identity | `InstrumentRegistry` / `build_ingest_registry` | Fail closed on unknown alias; no symbol leakage |
| Canonical bars | `Bar` (III.1) | Open/high/low/close/volume, source timestamp, provider, finality |
| Session / research-day alignment | `session_bounds_utc`, `ResearchDayRegistry`, `bar_ownership` | Declared clock; no invented calendars |
| Data quality | `QualityPolicy`, `QualityFlag`, `DataOutcome` | Blocking vs warning; degraded never promoted to OK |
| Freshness | `_classify_freshness` (FRESH/STALE/FORMING/NO_OBSERVATION) | Last bar close vs clock; timeframe-aware |
| Model/runtime consumption | `ModelBinding`, `Layer`, `PipelineContext` | Raw observations separated from model state |
| Governed intelligence view | `MarketView` (service layer) | Only authorized consumer fields |
| Application | `create_market_router` + `/cerebus` frontend | Auth + capability gated; readiness anonymous |

## 2. What is deliberately NOT done

- No synthetic bars to fill missing market observations (gaps stay visible).
- No forming bar reported as final (finality decided by III.1 cutoff).
- No raw provider payloads to consumers.
- No credentials, storage paths, or secrets in consumer payloads.
- No wall clock inside `app/forge.market_data` (kernel stays deterministic).
- No new market-data engine; Book III is not rebuilt.

## 3. Operational states (serving states, not quality flags)

`NOT_CONFIGURED`, `CONFIGURED_NOT_QUALIFIED`, `READY`, `DELAYED`, `STALE`, `MARKET_CLOSED`, `PARTIAL_COVERAGE`, `PROVIDER_FAILURE`, `UNAVAILABLE`.

Mapped through existing governing vocabulary where possible; any additive consumer status does not alter frozen market-quality or refusal semantics.
