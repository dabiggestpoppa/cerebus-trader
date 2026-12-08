# EXISTING_INFRASTRUCTURE_AUDIT.md

**BA-53 §1 — Existing Infrastructure Reconciliation**
**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`

## 1. Work-package completion status

| Work package | Scope | Status | Basis |
|---|---|---|---|
| WP-2 | Consumer route admission | Implemented | `/forge/v1/ask`, `/forge/v1/ask/readiness` admitted via BA-51 `ADMISSION_AMENDMENT.md` §3 A-51.1; frozen `routes.py` byte-identical |
| WP-3A | Provider selection | Complete (catalog only) | Twelve Data, Polygon, Kraken in provider registry; no live selection evidence |
| WP-3B | Adapter implementation | Implemented (contract layer) | `TwelveDataAdapter`, `KrakenAdapter`, `PolygonAdapter`; 66 mock/contract tests in `test_forge_market_data_provider_integration.py`; six `X` external names deliberately absent |
| WP-3C | Real provider qualification | Not executed | No credentials purchased; no live provider requests; SPX/ETHUSD unconfirmed |
| WP-3D | Operational parity | Not executed | No replay/reproduction against live feeds |
| WP-4 | Durable retention | Not executed | No durable market-data retention implemented; migrations frozen (001–004) |

## 2. Implemented vs fixture-only vs unexecuted

### Implemented (deterministic, offline)

- `app/forge/market_data/` — frozen III.1 kernel (bars, clocks, sessions, quality, reconciliation, research-day). 11 `.py` files, byte-identical to HEAD.
- `app/forge/market_data_ingest/` — capture, canonicalize, backfill, replay, routing, stream, providers, registry. Adapter contracts and mock tests.
- `app/forge/model_runtime/`, `app/forge/state_engine/`, `app/forge/setup_engine/`, `app/forge/intelligence_api/` — deterministic model/runtime pipeline, frozen.
- `app/forge/ask_cerebus/retrieval/intelligence.py` — IV.4/IV.5 governed retrieval seam.
- `app/forge/service/routes.py` — frozen IV.6 surface, byte-identical (hash pinned).
- BA-51 connected Ask CEREBUS: `app/forge/service/ask_routes.py`, `composition.py`, `offline_corpus.py`, `offline_inference.py`, `application.py`.
- BA-52 CEREBUS frontend at `/cerebus` (same-origin static HTML/CSS/JS).

### BA-53 additions (this build, service layer only — not Book III kernel)

- `app/forge/service/market_feed.py` — `MarketDataFeed`: governed feed coordinator over Book III ingestion.
- `app/forge/service/market_routes.py` — `GET /forge/v1/markets`, `/markets/{instrument}`, `/markets/{instrument}/bars`, `/markets/readiness`.
- `app/forge/service/ask_routes.py` — added `GET /ask/session/verify`.
- `app/forge/frontend/static/js/cerebus.js` — rewritten: memory-only token, session-verify, logout abort, market dashboard + chart, fixture labeling.
- `app/main.py` — market router attached; dev cred logging gated on `ENVIRONMENT=="dev"`.
- `tests/test_forge_market_http_integration.py` — 31 new governed market HTTP tests.

### Fixture-only acceptance (not live data)

- Book III fixtures under `implementation/forge/book_iii/bloc_iii_1/fixtures/` are synthetic bar slices labeled `SYNTHETIC_FIXTURE`.
- Provider integration tests use scripted transports (`_StubProvider`, scripted `CandlePage`); no network, no credentials, no wall clock.

### Unexecuted external requirements

- WP-3C real provider qualification (no live feed).
- WP-3D operational parity against live observations.
- WP-4 durable retention.
- Live provider activation behind operator authorization.

## 3. Frozen boundaries preserved

- `app/forge/market_data/` untouched (no FastAPI, no wall clock, no game concepts in III.1 package).
- `app/forge/service/routes.py` byte-identical (hash `145757e0...`).
- Book I–III and Book IV frozen trees byte-identical (tree-id guards in `test_forge_book_v_runtime_citation_authority.py`).
- BA-53 market surface mounted as a separate router so frozen `routes.py` stays byte-identical (BA-51 pattern).
