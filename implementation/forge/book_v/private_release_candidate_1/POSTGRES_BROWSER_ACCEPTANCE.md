# Postgres browser acceptance — executed

## Status

**EXECUTED in BA-56 R6.** Lane E ran Chromium (Playwright) against the
PostgreSQL-backed private-staging container with an independent Session B
credential and passed every check, including
`research inventory carries evidence count=10`. Hosted run `48383989985`,
commit `767197e`; receipt `E_browser_acceptance=PASS`.

## R5 record (not executed on the R5 build host)

## What must be demonstrated (deferred to hosted container acceptance lane)

Against the containerized private-staging composition:

1. Operator login (provisioned operator credential).
2. Canonical research answer (source-backed, unratified statistic).
3. Governed refusal (capability-gated research detail).
4. Models inventory (8 models, XAUUSD materializable).
5. Research inventory (evidence list with missing sources).
6. Conditional statistic with its limitations (EV-GATE-09, UNRATIFIED).
7. Gold model partial-materialization state (structural_levels empty, limitation named).
8. Correct historical snapshot retrieval (requested checkpoint, not latest).
9. Current-market refusal over synthetic observations (CURRENT_MARKET_NOT_ADMISSIBLE).
10. Market availability status (CONFIGURED_NOT_QUALIFIED, not qualified).
11. Operational readiness (READY / DEGRADED with honest dependency states).
12. Session expiration (bounded TTL refused after expiry).
13. Session revocation (durable revocation closes all surfaces).
14. Logout (`/session/revoke`).
15. Desktop and mobile navigation.

Assert actual HTTP responses and rendered values. Capture sanitized screenshots.

## BA-55 evidence preserved separately

BA-55 browser acceptance (SQLite, 27/27, 8 sanitized screenshots) remains at
`implementation/forge/book_v/private_deployment_qualification_1/`. It is **not**
relabeled as PostgreSQL browser acceptance. The PostgreSQL browser acceptance
will be produced when the container lane is executed on a host with Docker.
