# OPERATOR_DATA_CONFIGURATION.md

**BA-53 §11 — Market Data Operator Authorization**
**Mode:** Offline preparation only. No provider activated, no data purchased.

## 1. Bounded execution envelope

Before any live market-provider request, the operator must complete this envelope:

| Field | Requirement |
|---|---|
| Exact provider | Twelve Data (recommended), Kraken, or Polygon — one at a time |
| Exact instrument | XAUUSD / SPX / ETHUSD — exact provider symbol spelling confirmed |
| Endpoint | Provider REST time series / OHLC; WebSocket only if explicitly authorized |
| Credential env var | Operator-provided secret via Sites → Secrets (never in chat, never committed) |
| Resolution | M5 and H1 only (BA-53 admitted timeframes) |
| Maximum historical window | 5 years (BA-53 bounded request) |
| Maximum requests | Per-provider rate limit; operator to set ceiling |
| Rate limit | Provider's documented limit; never exceeded |
| Permitted expenditure | $0 — no paid subscription without separate authorization |
| Data retention permissions | Observations retained only as canonical bars; no raw provider payloads |
| Private display permissions | Commercial-display license confirmed before any consumer rendering |

## 2. Credential handling

- Credentials are never read, printed, logged, committed, or placed in client code.
- Dev operator credential (`FORGE_ASK_DEV_TOKEN`) is printed at startup in `dev` environment only and gated on `ENVIRONMENT=="dev"`.
- Production credentials are injected by Sites at deploy time; local development uses `allowInsecureLocalhost` only.

## 3. What is NOT authorized by this build

- Activating an unapproved provider.
- Purchasing data or subscriptions.
- Unauthorized provider requests.
- Exceeding the bounded historical window or rate limit.
- Returning raw provider payloads to consumers.

## 4. If credentials are unavailable

The entire offline-connected application path is complete without credentials. The feed reports `NOT_CONFIGURED` and all priority instruments render honest unavailable states. Report the named external blocker: `MARKET_INTELLIGENCE_CONNECTED_AWAITING_OPERATOR_DATA_ACCESS`.
