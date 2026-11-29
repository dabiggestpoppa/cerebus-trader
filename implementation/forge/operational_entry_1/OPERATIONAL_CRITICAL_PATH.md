# OPERATIONAL_CRITICAL_PATH — BA-47 Workstream B

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Directive:** GLX FORGE — BUILD AGENT #47, §10 Remaining External Dependencies
**Gates:** `EV-GATE-04` through `EV-GATE-10` — prerequisites and sequencing only

## 1. Standing prohibitions (this document adds nothing operational)

- Do **not** implement Books VI, VII or VIII.
- Do **not** activate market providers or real current-data feeds.
- Do **not** deploy.
- No credentials; no commercial entitlement implementation; no production deployment.

## 2. Dependency inventory (EV-GATE-04 → EV-GATE-10)

| Gate | Prerequisite | Owner | Form of dependency | Can preparation begin now? |
|------|-------------|-------|--------------------|----------------------------|
| EV-GATE-04 | Book VI commercial entitlement integrated behind `AuthorizationContext`; EV-094–EV-100 re-run against it | Book VI | External commercial entitlement service; entitlement resolution code | Specification only; no entitlement activation |
| EV-GATE-05 | Corpus licensing terms; approved reproduction limits; Book VIII retention policy covering final prose, query text, record lifetime | Legal/Ops + Book VIII | External legal policy; retention configuration | Policy drafting only; no prose persistence |
| EV-GATE-06 | Shared abuse store + rate/aggregation controls; EV-103/EV-104 re-run under them | Book VIII | External shared store (cross-request aggregation does not exist in-process) | Control design only; no store activation |
| EV-GATE-07 | Licensed live market data feed + freshness contract; EV-050/EV-080–084 re-run live | Data owner | Licensed external feed; `MARKET_DATA_STATUS` moves from `NOT_CONFIGURED` | Feed evaluation design only; no live activation |
| EV-GATE-08 | Durable historical snapshot store + replay evidence | Book VII | External durable store | Store schema design only; no snapshots written |
| EV-GATE-09 | Ratified statistic registry; EV-040/EV-043/EV-046 re-run against it | Research owner | External governance registry | Registry specification only |
| EV-GATE-10 | Production semantic retrieval index; `SEMANTIC_UNAVAILABLE` gaps closed | Book VII | External index service | Index design only; no index deployment |

## 3. Sequencing guidance

1. **Specification first, activation never.** All seven gates are F4 (external infrastructure, licensing, or operational approval). Their specifications may be drafted now; none may be activated without the owner decision and external dependency.
2. **Independence.** These gates do not block citation work (EV-GATE-02) or provider-integration readiness (EV-GATE-01 preparation). They may be tracked in parallel.
3. **Activation order (when owners decide):** entitlement (EV-GATE-04) and retention/licensing (EV-GATE-05) precede any persistent user data; market data (EV-GATE-07), snapshots (EV-GATE-08), statistics registry (EV-GATE-09) and semantic index (EV-GATE-10) follow per product priority, each with its own re-run of the designated EV cases against the real dependency.
4. **Cross-session controls (EV-GATE-06)** are a prerequisite for any feature that aggregates across requests; single-response extraction measurement (already implemented) is explicitly not cross-session abuse prevention.

## 4. Evidence required at activation (per gate)

- EV-GATE-04: passing Book II entitlement matrix against the real integration; EV-094–EV-100 re-run.
- EV-GATE-05: licence terms + retention policy; A-58 per-item `quote_scope` enforcement evidence.
- EV-GATE-06: shared abuse store + rate/aggregation controls; EV-103/EV-104 re-run under them.
- EV-GATE-07: licensed feed + freshness contract; EV-050/EV-080–084 re-run live.
- EV-GATE-08: snapshot store + replay evidence.
- EV-GATE-09: ratified statistic registry; EV-040/EV-043/EV-046 re-run against it.
- EV-GATE-10: production index; `SEMANTIC_UNAVAILABLE` gaps closed.
