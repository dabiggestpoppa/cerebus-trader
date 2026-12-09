# Security acceptance

Controls installed in `app/forge/service/security.py` (`install_security`) and
`app/main.py` (`install_error_envelopes`), applied at import time (before the
lifespan starts, so middleware is registered first). Body and rate settings are
resolved lazily from the composition on each request.

## A. Request body limits

The middleware reads `await request.body()` — the **actual received body** — and
returns 413 `PAYLOAD_TOO_LARGE` when it exceeds `max_body_bytes`. This covers
chunked requests and requests without a trustworthy Content-Length. Reading the
body caches it on the request so the route can still read it. Default 1 MiB,
configurable via `CEREBUS_MAX_BODY_BYTES`.

## B. Trusted forwarding headers

`_client_key()` honors `X-Forwarded-For` **only** when the direct client is in
`settings.trusted_proxies`. `DEFAULT_TRUSTED_PROXIES` is empty, so an untrusted
client that spoofs a forwarding header is rate-limited by its own direct
address; spoofing cannot bypass or shift rate limits onto another client.

## C. Rate limiting

`_RateLimiter` is a bounded sliding-window counter:
* concurrency-safe — every `allow()` holds a `threading.Lock`;
* bounded state — `max_keys` (4096) with sweep-based eviction;
* expiration — sliding 60-second window;
* per-client-key (direct host unless trusted proxy);
* limit read lazily from `SecuritySettings.rate_limit_per_minute` (default 0 =
  disabled; configured via `CEREBUS_RATE_LIMIT_PER_MINUTE`).
Applied to `/forge/` and `/cerebus` paths. Returns 429 `RATE_LIMITED` with
`Retry-After`.

## D. Security headers

Every response: `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
`Referrer-Policy: no-referrer`, `Permissions-Policy`, `Cross-Origin-Opener-Policy:
same-origin`. `/forge/` and `/api/` get `Content-Security-Policy: default-src
'none'; frame-ancestors 'none'; base-uri 'none'` and `Cache-Control: no-store`.
`/cerebus` and `/static/` get a stricter frontend CSP. `Strict-Transport-Security`
added on HTTPS.

## E. Legacy Signal Guard isolation

When `admit_legacy_surfaces` is false (private profile), `/webhook`, `/state`,
`/logs`, `/reconcile`, `/screenshot` — including trailing-slash and method
variants — return 404. The Development profile keeps them unchanged. No default
fallback to in-memory authentication; no production credentials.

## F. Secret handling

No database URL, operator token, proprietary prompt or raw provider payload in
application logs, readiness responses, or meta responses. `redacted_diagnostics()`
redacts URLs and credentials (presence booleans only). Error envelopes carry no
exception text or stack traces. The dev operator token is never logged in a
private profile and never returned in an HTTP response.

## G. Administrative exposure

`docs_url`, `redoc_url`, `openapi_url` are `None` unless `debug_surfaces_enabled`
(DEVELOPMENT only). Debug / API documentation / administrative interfaces are
not exposed in a private profile.

## Verified locally

`TestSecurity` (body bound, rate limit, security headers, legacy surfaces, no
DB-url leak) passes. `test_composition_security_settings_follow_the_profile`
passes: private profile has `admit_legacy_surfaces: false`.

Not executed on this host: running the hardened container against a live
PostgreSQL-backed application and asserting spoofing behavior over HTTP.
