# BROWSER_ACCEPTANCE.md

**BA-53 §13 — Actual Browser Demonstration**
**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Server:** `ENVIRONMENT=dev py -3 -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
**URL:** `http://127.0.0.1:8000/cerebus`

## 1. Browser acceptance script (reproducible Playwright)

A Playwright script exercises, against the live local server:

1. Secure session entry: paste the dev bearer token printed at startup → `/forge/v1/ask/session/verify` returns `SESSION_VALID` → app shell appears.
2. Invalid bearer credentials cannot unlock the UI: 401 → login error, app shell stays hidden.
3. Ask CEREBUS: POST `/forge/v1/ask` returns a governed answer or refusal; history renders.
4. XAUUSD / SPX / ETHUSD market views: GET `/forge/v1/markets/{instrument}` renders authorized state/price/provider/freshness/session/model/bias/evidence or an honest unavailable state.
5. Historical chart: GET `/forge/v1/markets/{instrument}/bars?timeframe=M5` draws the canvas chart when READY; absent when not.
6. Provider readiness: GET `/forge/v1/markets/readiness` (anonymous) reports observed `NOT_CONFIGURED` offline.
7. Freshness and provenance: bars carry `provider`, `finality`, `source_timestamp`, `provenance`.
8. Current-state unavailable behavior: unconfigured instruments render `NOT_CONFIGURED` / `UNAVAILABLE`.
9. Responsive layouts: desktop and mobile viewports.
10. Logout and revoked-session handling: logout clears memory-only token and aborts pending requests; revoked credential → 401 → login screen.

Screenshots are captured for desktop (1280×800) and mobile (390×844) at: login, ask, XAUUSD view, SPX view, ETHUSD view, chart, readiness, freshness, unavailable states.

## 2. Screenshots

To be captured against `http://127.0.0.1:8000/cerebus` with the dev server running and the dev bearer token from startup logs:

- `screenshots/desktop-login.png`
- `screenshots/desktop-ask.png`
- `screenshots/desktop-markets-xauusd.png`
- `screenshots/desktop-markets-spx.png`
- `screenshots/desktop-markets-ethusd.png`
- `screenshots/desktop-chart.png`
- `screenshots/desktop-readiness.png`
- `screenshots/desktop-unavailable.png`
- `screenshots/mobile-login.png`
- `screenshots/mobile-markets.png`

No credentials captured in screenshots.

## 3. Commit

Reproducible browser tests committed under `tests/` (Playwright specs) alongside this evidence package.
