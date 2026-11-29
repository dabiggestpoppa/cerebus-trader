# OPERATIONAL_HANDOFF — EV-GATE-02 — Remaining Gates and Recommended Next Rung

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Gate:** `EV-GATE-02` — IV.5 public citation presentation contract (R26 of IV.5)
**Directive:** GLX FORGE — BUILD AGENT #46, Phase 12 — inventory remaining EV-Gates; recommend the next implementation rung; do not implement it.

Basis: `implementation/forge/book_iv/bloc_iv_5/FEASIBILITY_GATE.md` (R1–R76), `implementation/forge/book_iv/bloc_iv_6/FEASIBILITY_GATE.md` (R1–R102, §4.1 gate register), `implementation/forge/operational_entry_1/OPERATIONAL_GATE_MATRIX.md` (BA-47 Workstream B).

## 1. EV-GATE-02 status

| Field | Value |
|-------|-------|
| Exact governing requirement | IV.5 public citation presentation contract (R26): accepted provenance presentation contract; IV.6 citation metrics re-baselined |
| Owner | Product/UX |
| Current implementation | OPTION B spec ratified; six additive citation-surface metrics implemented; Book V adapter/policy/renderer; citation-authority sidecar consumed; fail-closed downgrade protection; canonical-vs-alias separation |
| Missing dependency | None binding |
| External configuration needed | None |
| Product-owner confirmation | Required (gate is not self-closed) |
| Work can begin independently of EV-GATE-02 | N/A (this gate) |
| Required acceptance evidence | Ratified spec + metrics baseline + green citation-surface suite + full regression — all present |

EV-GATE-02 is the only gate with all binding criteria implemented; it awaits product-owner confirmation (`READY FOR CLOSURE`).

## 2. Remaining EV-Gates inventory

| # | Gate | Exact authoritative requirement | Owner | Current implementation | Missing dependency | External configuration | Can begin independently of EV-GATE-02? | Required acceptance evidence |
|---|------|--------------------------------|-------|------------------------|--------------------|------------------------|----------------------------------------|------------------------------|
| 1 | EV-GATE-01 | IV.4 provider, tokenizer, pricing and privacy prerequisites before first controlled real-provider evaluation | Gateway owner + operator | Book II provider abstraction, `GatewayService`, `RoutingPolicy`, `GatewayBudget`, fake providers, `SimulatedClock`; no real provider wired (`production_authorized = false`) | Real provider integration, credential provisioning, tokenizer/pricing table, privacy approval, controlled evaluation run | Provider credentials/endpoints (names only; values via Sites Secrets) | Yes (harness/fakes exist; no live calls) | Signed provider/privacy approval + real-provider evaluation run |
| 3 | EV-GATE-03 | IV.5 current-data materiality/cutoff and acceptable false-refusal rate | Product owner | Freshness validator (R54–R56); interim law: unconfigured policy refuses | Written materiality policy; cutoff definition per model family; false-refusal measurement | Cutoff configuration names | Yes (policy drafting) | Written materiality policy + threshold decision + A-53 fixture matrix |
| 4 | EV-GATE-04 | Book VI commercial entitlement resolution integrated behind `AuthorizationContext`; EV-094–EV-100 re-run against it | Book VI | Entitlement mechanism exists (Book II policy); no commercial entitlement implemented | Book VI entitlement integration; re-run of EV-094–EV-100 against it | Entitlement service config | Yes (mechanism only; not commercial acceptance) | Passing Book II entitlement matrix against real integration; EV-094–EV-100 |
| 5 | EV-GATE-05 | IV.5 corpus licensing and prose retention | Legal/Ops + Book VIII | `quote_scope` per item; metadata-only prose default | Licence terms; approved reproduction limits; retention policy (Book VIII) | Licence terms store | Yes (policy drafting) | Licence terms + retention policy; A-58 per-item `quote_scope` enforcement |
| 6 | EV-GATE-06 | Cross-session corpus-extraction protection: shared abuse store + rate/aggregation controls; EV-103/EV-104 re-run | Book VIII | Single-response extraction measurement only; no shared store | Shared abuse store; rate/aggregation controls; re-run under them | Store endpoints/credentials | Yes (spec drafting) | EV-103/EV-104 re-run under controls; denial stability |
| 7 | EV-GATE-07 | Real current-market provider: licensed feed + freshness contract; EV-050/EV-080–084 re-run live | Data owner | `MARKET_DATA_STATUS = NOT_CONFIGURED`; freshness validator stubs | Licensed market feed; freshness contract; live re-run | Market data licensing approval; feed credentials/endpoints | No (requires license) | EV-050/EV-080–084 re-run live against licensed feed |
| 8 | EV-GATE-08 | Durable historical snapshots: snapshot store + replay evidence | Book VII | None | Snapshot store; replay evidence | Store endpoints | No | Snapshot store + replay evidence |
| 9 | EV-GATE-09 | Governed statistics, N and small-N policy | Research owner | IV.5 `AuthorizedEvidenceStatistic` fields; population/N/small-N rendering | Ratified statistic registry; re-run EV-040/EV-043/EV-046 against it | Registry config | Yes (registry spec) | EV-040/EV-043/EV-046 re-run against registry |
| 10 | EV-GATE-10 | Real semantic retrieval: production index; `SEMANTIC_UNAVAILABLE` gaps closed | Book VII | None (semantic retrieval not in scope; IV.2 excluded) | Production semantic index; gap remediation | Index endpoints/credentials | No | Production index; `SEMANTIC_UNAVAILABLE` gaps closed |
| 11 | EV-GATE-11 | IV.5 refusal-precedence ratification: six-code ordering and user-facing wording | Product/Governance | Six refusal codes frozen (`REFUSAL_CODES`); `REFUSAL_PRECEDENCE`; `refusal_for()` ordering implemented; tests `test_ba45_six_refusal_codes_preserved`, F-07a Option C | Ratified precedence/wording document (owner) | None | Yes (document drafting) | Signed precedence/wording document + A-63 fixtures |
| 12 | EV-GATE-12 | Human/operator review execution: completed `HumanReviewRecord` set for EV-117–EV-120 | Operator (CEREBUS reviewer) | `HumanReviewRecord` schema; review routing (`DisagreementDisposition`); agreement scoring; absent review = BLOCKED | Completed human reviews for EV-117–EV-120 | Review tooling access | Yes (reviewer onboarding) | Completed `HumanReviewRecord` set; disposition outcomes |
| 13 | EV-GATE-13 | Launch threshold ratification referencing `SCORING_V1` metric ids | Product owner | `SCORING_V1` metric inventory exists (IV.6 evaluation); verdicts BG-A/BG-C | Signed threshold table | Threshold config names | Yes (table drafting) | Signed threshold table + measured baseline vs thresholds |

Notes:
- EV-GATE-02 does not block any other gate, and no other gate blocks EV-GATE-02.
- F3 gates require owner decisions; no fixture or test substitutes for them (IV.6 FEASIBILITY_GATE.md classification law).
- F4 gates require external infrastructure/approval; implementation may be specified but not activated.
- `BG-C` stays BLOCKED independently of EV-GATE-02 (pending the IV.2/IV.3 content-digest contract decision and other F4 production gates).

## 3. Recommended next implementation rung

**Next rung: advance EV-GATE-11 (IV.5 refusal-precedence ratification).**

Rationale:

- It is an **F3 owner decision** with no external infrastructure dependency (unlike F4 gates EV-GATE-01/04/05/06/07/08/10, which need credentials, licences, stores, or feeds).
- The implementation mechanism already exists (six refusal codes frozen, `REFUSAL_PRECEDENCE`, `refusal_for()` ordering, six-code tests pass) — only the **signed precedence/wording document** from the Product/Governance owner is missing.
- It can begin immediately and independently of EV-GATE-02.
- It is a dependency of EV-GATE-01 (provider/privacy approval) and EV-GATE-13 (launch thresholds), so closing it unblocks downstream gates.
- Acceptance evidence is concrete and bounded: signed precedence/wording document + A-63 fixtures.

Do not implement this rung here. The Product/Governance owner produces the signed precedence/wording document; implementation already exists and requires no code change beyond ratification recording.

Secondary option (if Product/UX is available): EV-GATE-03 (materiality policy + threshold decision) — also F3, policy drafting, no external dependency, but depends on EV-GATE-07 for its live aspect.

Gates that must wait (F4, external): EV-GATE-01, EV-GATE-04, EV-GATE-05, EV-GATE-06, EV-GATE-07, EV-GATE-08, EV-GATE-10 — none can reach production acceptance without external configuration/approval.
