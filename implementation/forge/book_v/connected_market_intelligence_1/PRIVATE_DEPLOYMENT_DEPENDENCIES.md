# PRIVATE_DEPLOYMENT_DEPENDENCIES.md

**BA-53 §15 / §16 — Regression, Publication, Final Report**
**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`

## 1. Startup commands

```
# Dev server (local only, no public deployment)
cd cerebus-trader
ENVIRONMENT=dev py -3 -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# Browser URL
http://127.0.0.1:8000/cerebus

# Dev bearer token: printed at startup in dev environment only
# Example log line:
# FORGE ask development credential (local only): Bearer fg-...

# Full regression
py -3 -m pytest -q
```

## 2. Test totals (observed, this build)

| Suite | Result |
|---|---|
| Full repository regression | 3087 passed / 29 skipped / 0 failed |
| New market HTTP integration tests | 31 passed |
| Affected BA-53 suites | 183 passed across market_data, market_data_provider_integration, ask_cerebus_api, ask_cerebus_evaluation_amendment1, market_http_integration |

Baseline preserved: 3087 passed / 0 failed / 29 skipped (matches pre-BA-53 baseline).

## 3. Commit and push

- Commit: append-only, branch `forge`
- Fast-forward push to `origin/forge` (authorized)
- Final commit SHA: `<to be filled at commit>`
- Verify hosted CI jobs (`test`, `postgres`) against the exact final SHA

## 4. CI results (placeholders — fill after push)

| Job | Status | SHA |
|---|---|---|
| test | pending | `<final-sha>` |
| postgres | pending | `<final-sha>` |

Independent CI (pre-build): `48093256805` — test SUCCESS `147572362024`, postgres SUCCESS `147572361324`.

## 5. Private deployment dependencies (blockers)

| Dependency | Status | Blocker |
|---|---|---|
| Licensed-feed qualification (Twelve Data / Kraken / Polygon) | Not started | EV-GATE-07 OPEN |
| Operator credentials (API keys via Sites → Secrets) | Not provided | No live provider requests |
| Commercial-display / redistribution license | Not confirmed | SPX/ETHUSD unconfirmed |
| BG-C | BLOCKED | — |
| Real provider qualification (WP-3C) | Not executed | No credentials |
| Operational parity (WP-3D) | Not executed | No live feed |
| Durable retention (WP-4) | Not implemented | Migrations frozen |

## 6. Final verdict

`MARKET_INTELLIGENCE_CONNECTED_AWAITING_OPERATOR_DATA_ACCESS`

## 7. Stop conditions honored

No public deployment. No unauthorized paid services. No unauthorized provider requests. No invented market data. No instrument substitution without explicit identification. No unauthorized LLM inference. No protected corpus transmission. No weakening of existing governance.
