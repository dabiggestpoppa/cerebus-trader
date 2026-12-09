# Security surface (§14)

`app/forge/service/security.py` installs every control. Each is
configuration-driven, so Development behaviour is unchanged unless a private
profile enables the rule.

## Controls

| Control | Behaviour | Verification |
|---|---|---|
| legacy surfaces | `/webhook`, `/state`, `/logs`, `/reconcile`, `/screenshot` answer `404` in a private profile | tests: each path returns `404`; the Development profile still answers |
| request body bound | `Content-Length` above `CEREBUS_MAX_BODY_BYTES` (default 1 MiB) answers `413`; a malformed value answers `400` | tests |
| rate bound | sliding window per client, `CEREBUS_RATE_LIMIT_PER_MINUTE`; over the limit answers `429` with `Retry-After` | tests |
| security headers | `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, `Cross-Origin-Opener-Policy: same-origin` | tests |
| CSP | `/forge/` and `/api/` get `default-src 'none'; frame-ancestors 'none'; base-uri 'none'`; `/cerebus` and `/static/` get a same-origin policy with `frame-ancestors 'none'` | tests |
| caching | protected API and frontend responses carry `Cache-Control: no-store` | tests |
| safe envelopes | a persistence failure answers `503` with a fixed shape; no exception text, no stack, no URL, no credential | tests |
| debug surfaces | `/docs`, `/redoc`, `/openapi.json` are enabled in DEVELOPMENT only | tests |
| credential handling | no token in a response body, a URL, a log line or a frontend asset; only a digest is stored | rehearsal and browser checks |

## Same-origin

The application serves the frontend and the API from one origin. There is no CORS
allow-list, because no second origin is needed. `frame-ancestors 'none'` and
`X-Frame-Options: DENY` prevent the terminal being embedded.

## Redaction

Error paths never echo the exception message. The persistence handler maps any
`PersistenceError` to a fixed `PERSISTENCE_UNAVAILABLE` body. The login screen
states that a credential is "missing, invalid, expired or revoked" without saying
which, so a refused login leaks no account state.

## Legacy isolation

The Signal Guard surfaces are isolated, not deleted: they still exist for
Development. This keeps one codebase and removes them from a private profile
without a risk of breaking the earlier tests that exercise them.

## Boundaries kept

* No external inference in any private profile: `inference.external_network_permitted`
  is `false` and the mode is `DETERMINISTIC_LOCAL`.
* No trading path is reachable; none was added.
* No credential is written into an evidence file. The rehearsal receipt records
  the session id and the digest only.
