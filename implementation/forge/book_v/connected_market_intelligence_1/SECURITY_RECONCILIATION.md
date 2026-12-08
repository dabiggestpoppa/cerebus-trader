# SECURITY_RECONCILIATION.md

**BA-53 §9 — BA-52 Security Reconciliation**
**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`

## A. Authentication

- Replaced the unauthenticated readiness-probe credential check with an authenticated session-verify endpoint: `GET /forge/v1/ask/session/verify`.
- An arbitrary nonempty token does not unlock the application shell; invalid/expired/revoked credentials return 401 `SESSION_INVALID`.
- Restored sessions are revalidated on restore and on each poll (30s interval).
- Expired and revoked credentials are refused; the frontend returns to the login screen.
- Logout sets `sessionActive = false` first and aborts the abort controller, so pending requests cannot repopulate state after logout.

## B. Development-only credentials

- `app/forge/ask_cerebus/composition.py`: synthetic operator provisioning and its credential are gated on `ENVIRONMENT=="dev"`. In any non-development environment, no operator is provisioned, no bearer token is issued, and nothing is logged.
- `app/main.py`: the dev credential is logged only in a development environment (`if bundle.dev_token:`); never in production or non-dev.

## C. Browser credential storage

- Credentials live in page memory only (`state.token = null` on init; never written to `sessionStorage`/`localStorage`/URLs).
- A reload clears the token; the operator signs in again.
- No credentials in localStorage, URLs, or committed artifacts.

## D. Readiness

- Hardcoded ready states replaced with actual backend dependency observations (`/forge/v1/markets/readiness`, anonymous).
- Missing measurements remain unavailable (NOT_CONFIGURED offline).

## E. Acceptance evidence

- The BA-52 commit did not contain Playwright scripts/screenshots. BROWSER_ACCEPTANCE.md records the reproducible Playwright scripts and screenshots to be captured against the live local server (see that doc).
- No credentials captured in screenshots.
