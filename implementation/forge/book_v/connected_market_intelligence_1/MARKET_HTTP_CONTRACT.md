# MARKET_HTTP_CONTRACT.md

**BA-53 §5 — Governed Market Intelligence HTTP Surface**
**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`

## 1. Endpoints (mounted on a separate router; frozen `app/forge/service/routes.py` byte-identical)

| Endpoint | Method | Auth | Capability | Purpose |
|---|---|---|---|---|
| `/forge/v1/markets` | GET | Bearer | `CAPABILITY_CORPUS_READ_MEMBER` | Every configured instrument state |
| `/forge/v1/markets/{instrument_id}` | GET | Bearer | `CAPABILITY_CORPUS_READ_MEMBER` | Governed market view for one instrument |
| `/forge/v1/markets/{instrument_id}/bars` | GET | Bearer | `CAPABILITY_CORPUS_READ_MEMBER` | Bounded canonical bars (M5/H1) |
| `/forge/v1/markets/readiness` | GET | Anonymous | None | Observed feed readiness (no credential) |
| `/forge/v1/ask/session/verify` | GET | Bearer | `CAPABILITY_CORPUS_READ_MEMBER` | Revalidate restored bearer session |

## 2. Authentication and capability enforcement

- Every protected surface requires a valid bearer credential issued by the existing `ForgeAuthenticationService`.
- An arbitrary nonempty token does **not** unlock anything; invalid/expired/revoked credentials return 401.
- Access requires `CAPABILITY_CORPUS_READ_MEMBER`; authenticated sessions lacking it return 403.
- Readiness (`/markets/readiness`) is anonymous and discloses observed dependency state only.
- Session revalidation runs on every restore/poll via `/ask/session/verify`; logout aborts pending requests.

## 3. Bounded requests and admitted resolutions

- `timeframe` query parameter admitted values: `M5`, `H1` only (422 `UNADMITTED_RESOLUTION` otherwise).
- Historical window bounded to 5 years maximum (422 `WINDOW_TOO_LARGE`).
- `limit` bounded 1–500.
- `start`/`end` must be timezone-aware ISO-8601; `end` after `start`.
- Authorized instrument identities only; unknown instruments return 404 `UNKNOWN_INSTRUMENT`; registered-but-unconfigured return `NOT_CONFIGURED`.

## 4. Response guarantees

- Only authorized consumer data is returned.
- No raw provider payloads, credentials, internal storage paths, or secrets in any response.
- No unrestricted historical extraction (bounded window + limit).
- Bar finality decided by the III.1 observation cutoff, never by the vendor; a forming bar is never reported as final.
- Provider identity travels as provenance on every observation.
- All envelopes carry `contract`, `request_id`, `Cache-Control: no-store`.

## 5. Contract version

`MARKET_CONTRACT = "FORGE_MARKETS_HTTP_V1"`; ask contract `FORGE_ASK_CEREBUS_HTTP_V1` (BA-51).
