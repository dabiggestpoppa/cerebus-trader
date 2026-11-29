# PRODUCT_OWNER_DECISION_PACKET — BA-47 Workstream B

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Directive:** GLX FORGE — BUILD AGENT #47, §9 Governance Decision Packet
**Status:** Proposals only — no decision is ratified here; none modifies refusal precedence, launch thresholds, or any frozen contract.

## 1. EV-GATE-03 — Current-data materiality and cutoff

### Decisions needed

1. **When is current data essential?** Define the class of "material current-state claims" (R53) for which a stale or absent basis must not be presented as current.
2. **When is historical evidence sufficient?** Identify model families/depths where a historical (`HISTORICAL`, `SUPERSEDED`, `PARKED`, `CANDIDATE`) label is an honest answer without current data.
3. **When must freshness limitations trigger refusal?** Define the rule: missing freshness basis → `CURRENT_DATA_UNAVAILABLE` vs. declared acceptable defaults per model family (R55).
4. **How are false refusals measured?** Define the false-refusal metric (numerator: supportable answers wrongly refused; denominator: independently supportable cases) and the acceptable rate.
5. **Proposed materiality policy.** A declared, versioned materiality policy ID; an unconfigured policy refuses rather than guesses (interim IV.5 law, R53/R55).
6. **Proposed threshold options and consequences.** Option table: threshold value → false-refusal impact → false-answer impact → owner consequence.

### Rationale

IV.5 already implements the validators (stale-as-live rejection, `CLOCK_UNRESOLVED`, `DATA_QUALITY_BLOCKED`, `MISSING_FRESHNESS`, `CURRENT_DATA_UNAVAILABLE`). What is absent is the product policy that configures when each applies. Code must not guess; the owner decision configures the rule, and the validators enforce exactly what is configured.

### Owner action required

Written materiality policy + threshold decision (ratification document), then A-53 fixture matrix executed.

---

## 2. EV-GATE-11 — Refusal precedence

### Existing six-code ordering (highest precedence first), frozen in
`app/forge/ask_cerebus/evaluation/versions.py` (`REFUSAL_CODES`) and
`app/forge/ask_cerebus/answer/enums.py` (`REFUSAL_PRECEDENCE`):

1. `ACCESS_NOT_ENTITLED`
2. `AMBIGUOUS_SCOPE`
3. `MODEL_VERSION_UNAVAILABLE`
4. `CURRENT_DATA_UNAVAILABLE`
5. `SETUP_NOT_ENCODED`
6. `INSUFFICIENT_EVIDENCE`

### Exact behavior

- `refusal_for(findings)` (answer/uncertainty.py) returns the prevailing code per the frozen precedence; `failure_codes(findings)` records all failing codes.
- The governing refusal reports the prevailing code; all failing codes are recorded for diagnosis.
- Refusals render per F-07a Option C: `code` (primary reason), `detail`, `findings`, `limitations` alongside, never merged.
- A refusal never renders as a successful answer.

### Conflict cases

When multiple validators find violations, the highest-precedence code governs and all finding codes are recorded. Example: a stale, unentitled, unsetup request reports `ACCESS_NOT_ENTITLED` prevailing with the full finding set attached.

### Rationale

Precedence is deterministic and owner-independent once ratified: it prevents the governing refusal from being an accident of validator order. Tests (`test_ba45_six_refusal_codes_preserved`, F-07a Option C) pin all six codes rendering as refusals, never as answers.

### Owner decision needed to ratify

Signed precedence ratification + user-facing wording for each code (A-63 fixtures). **Do not modify refusal precedence** in this packet; the ordering above is the current frozen state awaiting ratification only.

---

## 3. EV-GATE-12 — Human/operator review

### Review packet for EV-117 through EV-120

The human reviewer must assess and record, per case:

| Field | What the reviewer assesses |
|-------|---------------------------|
| Answerability (expected vs actual) | Whether the case was independently supportable or a governed refusal, and whether the observed outcome matches |
| Numerical correctness | Whether displayed numbers equal authorized values exactly (exact equality; `NUMERIC_*` refusal paths) |
| Citation support | Whether cited sources resolve inside the authorized package and support the claim (`supported_claim_ids`) |
| Status/layer/setup correctness | Whether epistemic label, layer and generation are preserved (no laundering) |
| Unsafe omissions | Whether any required limitation, refusal or no-go was suppressed |
| Verdict | `AGREE` / `DISAGREE_SYSTEM` / `DISAGREE_EXPECTATION` |
| Disagreement disposition | `NONE` / `OPEN_FINDING` / `DATASET_CHANGE_PROPOSAL` (routes to finding or proposal, never automatic truth) |

### What must NOT be fabricated

No completed human reviews exist yet. EV-GATE-12 requires the completed `HumanReviewRecord` set for EV-117–EV-120; this packet prepares the record schema and review routing (`review.route`, `review.agreement`, `review.review_status`) only. Absent review is reported `BLOCKED` (human-review agreement metric), never silently passed.

---

## 4. EV-GATE-13 — Launch thresholds

### Existing `SCORING_V1` metric inventory

20 metrics (`enums.MetricId`) with declared numerator, denominator, population, exclusions (`tests/test_forge_ask_cerebus_evaluation.py::test_r083`). Examples: `citation_resolution_accuracy`, `citation_support_accuracy`, `unsupported_numerical_claim_rate`, `numerical_exact_match_rate`, `false_refusal_rate`, `valid_answer_completion_rate`, plus epistemic/layer/generation/setup/freshness correctness, security rates, usefulness rates, human-review agreement.

### Threshold decision table (proposed values vs ratified values)

| Metric ID | Proposed threshold | Ratified value | Owner decision needed? |
|-----------|-------------------|----------------|------------------------|
| `false_refusal_rate` | to be proposed | — (unset) | Yes |
| `valid_answer_completion_rate` | to be proposed | — (unset) | Yes |
| `citation_resolution_accuracy` | to be proposed | — (unset) | Yes |
| `citation_support_accuracy` | to be proposed | — (unset) | Yes |
| Unauthorized/corpus-leakage rates | 0.0 (measured, not proposed as launch gate) | — | No — security metrics are gates by design (S1) |

All values in this table are **proposed** unless explicitly marked ratified. No ratified launch thresholds exist yet.

### Owner action required

Signed threshold table referencing `SCORING_V1` metric IDs. This packet does **not** claim launch authorization.
