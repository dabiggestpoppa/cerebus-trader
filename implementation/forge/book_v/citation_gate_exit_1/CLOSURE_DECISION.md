# CLOSURE_DECISION — EV-GATE-02 — BA-47 Workstream A

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Gate:** `EV-GATE-02` — IV.5 public citation presentation contract (R26 of IV.5)
**Owner:** Product/UX
**Directive:** GLX FORGE — BUILD AGENT #47, §5 Definitive EV-GATE-02 Scope Decision

## 1. Decision (exactly one)

**READY FOR OWNER CLOSURE**

All binding citation requirements of EV-GATE-02 are satisfied:

1. Ratified citation-surface specification — OPTION B, product-owner ratified,
   documented in `BOOK_V_CITATION_SURFACE_CONTRACT_V1.md`, record in
   `PRODUCT_OWNER_RATIFICATION_V1.md` and `RATIFICATION_SUPPLEMENT_V1.md`.
2. IV.6 citation metrics re-baselined against that specification —
   `CITATION_METRIC_BASELINE_V1.md`, additive metrics in
   `app/forge/ask_cerebus/evaluation/citation_surface.py`, V1 metrics/fixtures/
   scoring frozen.

The gate may be marked CLOSED upon product-owner confirmation of the closure
evidence. This document does not self-close the gate; owner confirmation is
required (BA-42 `RATIFICATION_SUPPLEMENT_V1.md` §4: "The gate may be marked
CLOSED upon product-owner confirmation of closure evidence").

## 2. Why BA-46's PARTIAL is superseded

BA-46 recorded `EV-GATE-02` verdict PARTIAL on the dimension "complete expanded
provenance", reasoning that the ratified corpus declares only per-source
self-digests (`sha256(source_ref_id)`) and lacks per-source *content* digests.
That reasoning mistakes a non-binding capability for a gate requirement:

- The binding closure evidence for EV-GATE-02 (ratified spec; IV.6 metrics
  re-baselined) does not mention source-artifact content hashing anywhere.
- R26 (IV.5 FEASIBILITY_GATE) is F3: accepted provenance presentation contract
  (labels/links allowed per surface) — no content-integrity obligation.
- The digest used by the authority contract is explicitly an *identifier
  binding* (`sha256(source_ref_id)`), stated in `citation_authority.py`,
  `AMENDMENT_CONTRACT.md` §4, `citation_policy.py` and `BOOK_V_HANDOFF.md` §4:
  it does not prove artifact integrity, completeness or content.

Therefore PARTIAL was an incorrect scope reading; the binding requirements are
met, and the content-digest capability is recorded separately as a future IV.2/
IV.3 contract-owner decision — it does not block citation closure.

## 3. Content-integrity scope decision

| Capability | Required by EV-GATE-02? | Disposition |
|------------|------------------------|-------------|
| Source-artifact content hashing (byte integrity) | No | Future dependency; IV.2/IV.3 contract-owner decision; not a gate blocker |
| Per-source identifier digest (`sha256(source_ref_id)`) | Yes (authority contract, BA-45) | Implemented and verified |
| Citation presentation contract (Option B) | Yes (R26) | Implemented, ratified |
| IV.6 citation metrics re-baseline | Yes (EV-GATE-02) | Implemented, additive V1 metrics |

Do not reopen IV.2 or IV.3 (prohibited). Do not introduce Evaluation V5
(prohibited). V4 is final and reproducible (`test_ba46_evaluation_v4_reproducible`).

## 4. Remaining gate state

- `BG-C` stays **BLOCKED** independently of EV-GATE-02 (pending the IV.2/IV.3
  content-digest contract decision and other F4 production gates).
- `BG-A`, `BG-B` unchanged: no deployment, route, migration, provider,
  entitlement or Book VI/VII/VIII work.

## 5. What is not done by this decision

No product-owner confirmation (owner action), no deployment, no live provider
call, no credentials, no commercial entitlement, no market-data activation,
no IV.2/IV.3 redesign, no new evaluation version.

## 6. Records

- Traceability: `GATE_REQUIREMENT_TRACE.md`
- Canonical reference assurance: `CANONICAL_REFERENCE_ASSURANCE.md`
- Authority downgrade repair: `AUTHORITY_DOWNGRADE_REPAIR.md`
- Acceptance results: `ACCEPTANCE.md`

## 7. Final-head CI (to be recorded when hosted CI reports)

| Job | Run ID | Status |
|-----|--------|--------|
| `test` | — | pending hosted CI at final HEAD |
| `postgres` | — | pending hosted CI at final HEAD |

Local verification: full repository regression green at final HEAD
(see `ACCEPTANCE.md` A-16); both jobs required SUCCESS at exact final HEAD
before the closure decision is considered operationally complete.
