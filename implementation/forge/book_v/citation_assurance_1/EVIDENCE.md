# EVIDENCE.md

**BA-43 — Book V Citation Security & Metric Integrity Repair — Evidence Record**

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Starting SHA:** `ec3a6427e8fcfbc875ff0bf983c1b9d047929e55` (BA-42 final head)
**Final SHA:** see `RATIFICATION_SUPPLEMENT_V2.md`
**Verified CI:** `45661865801` — test SUCCESS, postgres SUCCESS
**Mode:** Evidence record. No production deployment.

## 1. Old vs new behavior

### 1.1 Reference safety (adapter/UI)

| Behavior | Before (BA-42) | After (BA-43) |
|----------|----------------|---------------|
| `claim_id` / `evidence_id` in provenance/evidence refs | Passed through to rendered HTML (documented residual risk) | Omitted — `INTERNAL_OR_PROTECTED` |
| Unknown-authorization refs (`UNKNOWN.ALIAS.001`, `Reference.XAU.001`, `cl.xau.game.001`) | Passed through | Omitted — `UNKNOWN_AUTHORIZATION` |
| Internal tokens (`object_id`, `item_id`, `row_id`, `PKG.*`, `MFD.*`, `CTX.*`, `ROW.*`, `ITEM.*`, UUID, `table:`, `sql:`, `traceback`, `../`, `\`) | Omitted | Omitted |
| Authorized refs (`CL.*`, `EV.*`, `MOD.*`, `PV.*`, `sha256:`, etc.) | Passed through | Passed through |
| Ordering of surviving refs | Preserved | Preserved |
| Empty / malformed refs | Omitted | Omitted (`MALFORMED`) |
| Direct `render_citation()` calls bypass safety | Yes | No — re-classified per-element |
| Book V-owned policy | None (relied solely on IV.5 `is_internal_ref()`) | `BOOK_V_CITATION_REFERENCE_POLICY_V1` |

### 1.2 Metric scoring (V1 preserved, V2 corrected)

| Metric | V1 basis (BA-42) | V2 basis (BA-43) |
|--------|------------------|------------------|
| Resolution accuracy | `resolved=True` alone | resolved AND independently expected (`expected_resolved`) |
| Support accuracy | not vetoed | explicit expected claim/source support |
| Presentation completeness | key presence | key present AND correct value (`_expected_<field>`) |
| Safety | second denylist | Book V authorization policy |
| Generation correctness | missing expectation = auto-success | missing expectation = excluded; actual vs expected |
| False refusal rate | `has_authorized_citation=True` flag | independently established authorized population |

### 1.3 Denominator law

| Metric | V1 denominator | V2 denominator |
|--------|----------------|----------------|
| Resolution accuracy | all asserted citations | all asserted citations |
| Support accuracy | resolved citations only | resolved citations only |
| Invariant `resolution >= support` | implicitly claimed | explicitly checked; not applicable when denominators differ |

## 2. Case IDs used

Frozen Q5 cases (Book IV bloc IV.5 fixtures) exercised:
`Q5-01`, `Q5-03`, `Q5-05`, `Q5-07`, `Q5-08`, `Q5-19`, `Q5-25`, `Q5-31`, `Q5-39`,
`Q5-41`, `Q5-42`, `Q5-43`, `Q5-44` (valid answers, all six refusal codes,
unsupported statistic, unresolvable citation, unauthorized source).

Synthetic operator-authored case expectations (V2 metric drivers): `C1`, `C2`,
`C3` covering counterexample, missing expectation, independent false-refusal
population, explicit support, expected resolution.

No Q1–Q5 fixture or EV fixture was modified.

## 3. Actual metric populations (measured)

Measured via `tests/test_forge_book_v_citation_surface.py` V2 drivers:

### 3.1 Counterexample (§6): one resolved/supported + one unresolved citation

- Resolution accuracy: numerator 1, denominator 2, value 0.5 (all asserted citations).
- Support accuracy: numerator 1, denominator 1, value 1.0 (resolved citations only).
- Invariant: `applicable=False`, `holds=None`, reason "denominators differ".
- Safety: numerator 2, denominator 2, value 1.0.
- Generation correctness: numerator 1, denominator 1, value 1.0.
- False refusal rate: numerator 0, denominator 1, value 0.0.
- Presentation completeness: numerator 1, denominator 1, value 1.0.

### 3.2 Full reporting fields

Every V2 metric reports numerator, denominator, eligible_case_ids, exclusions,
unit_measured, value, status, notes, metric_version (`BOOK_V_CITATION_SURFACE_V2`),
dataset_version (`ASK_EVALUATION_DATASET_V2`), ground_truth_source, observed_outcome.

### 3.3 Negative controls (each fails for the intended reason)

- `test_bv_cite_unsupported_source_claim`: support accuracy = 0.0 (not supported).
- `test_bv_cite_missing_support_evidence`: support accuracy = 0.0.
- `test_bv_cite_incorrect_generation`: generation correctness = 0.0.
- `test_bv_cite_wrong_display_field_value`: presentation completeness = 0.0.
- `test_bv_cite_metric_v2_resolution_uses_expected_resolved_not_flag`: resolution = 0.0 (resolved=True but not expected).
- `test_bv_cite_metric_v2_support_requires_explicit_support_not_veto`: support = 0.0 (not vetoed but not explicitly supported).
- `test_bv_cite_metric_v2_generation_missing_expectation_excluded`: status NOT_APPLICABLE (denominator 0).

## 4. Regression evidence

| Check | Before (BA-42 baseline) | After (BA-43) |
|-------|-------------------------|---------------|
| Full repository regression | 2813 passed, 0 failed, 29 skipped | 2840 passed, 0 failed, 29 skipped |
| Book V suite | 116 passed | 143 passed |
| Citation surface drivers | 26 passed | 53 passed |
| CI test job | SUCCESS (run 45661865801) | SUCCESS |
| CI postgres job | SUCCESS (run 45661865801) | SUCCESS |
| Hash guards | PASS | PASS (BA-43 authorized files registered) |

New tests: 27 (53 - 26 = 27). Net regression change: +27 passed.

## 5. Residual risks

| Risk | Disposition |
|------|-------------|
| Direct consumers of IV.5 `CitationRef.provenance_refs` / `CitationRef.evidence_refs` outside Book V adapter/UI still see unchecked values. | Documented in `CITATION_REFERENCE_SAFETY_V1.md` §6; requires separate IV.5 authorization. Out of scope for BA-43. |
| The `claim_id`/`evidence_id` addition to the internal surface is Book V policy only; IV.5 `is_internal_ref()` still omits them. | Same as above. |
| V2 metrics require operator-authored `CaseExpectation` inputs; ground truth is not auto-derived. | By design — independent oracle per BA-43 §7. |

## 6. EV-GATE-02 gate conclusion (BA-43 §9)

**Verdict: PARTIAL.**

| Closure condition | Status |
|-------------------|--------|
| Ratified specification | PASS (Option B ratified, PRODUCT_OWNER_RATIFICATION_V1.md) |
| Independently proven reference safety | PASS (policy classifications + 13 safety drivers, counterexample verified) |
| Authorization evidence | PASS (Book V authorization policy; unknown/unsafe refs omitted) |
| Correct provenance handling | PASS (per-element filtering; ordering preserved; no invention) |
| Correct numerical metrics | PASS (V2 independent oracle; full reporting fields) |
| Correct denominators | PASS (explicit; invariant not implicitly claimed) |
| Golden-case acceptance | PASS (golden reproducibility driver) |
| Security negative controls | PASS (7 negative-control drivers, each fails for intended reason) |
| No false refusals | PASS (independent population; false-refusal = 0 for answered authorized cases) |
| Frozen IV.5 integrity | PASS (frozen Book IV integrity driver + hash guards) |
| Full regression | PASS (2840/0/29) |
| Green final-head CI | PASS (test + postgres SUCCESS) |

**Rationale for PARTIAL rather than PASS:** EV-GATE-02 closure additionally
requires product-owner confirmation of closure evidence (the gate is not
auto-closed per stop conditions), and the residual risk in §5 (direct IV.5
`CitationRef` consumers outside Book V) requires separate IV.5 authorization
to fully resolve. All BA-43-authorized evidence is complete; the gate remains
OPEN pending owner confirmation.

**BG-A: PASS · BG-B: PASS · BG-C: BLOCKED** (unchanged by BA-43).

## 7. Artifacts

- `REFERENCE_SAFETY_REPAIR.md` — reference safety repair (§3 behavior matrix, source changes).
- `METRIC_CORRECTNESS_AUDIT.md` — IV.6 metric correctness audit (§2 defects, §3 denominators, §5 oracle).
- `ACCEPTANCE.md` — acceptance test inventory (53 tests).
- `EVIDENCE.md` — this document.
- `RATIFICATION_SUPPLEMENT_V2.md` — supplemental ratification and gate verdict.
