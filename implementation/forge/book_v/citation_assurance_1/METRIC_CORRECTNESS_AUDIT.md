# METRIC_CORRECTNESS_AUDIT.md

**BA-43 — Book V Citation Security & Metric Integrity Repair — IV.6 Additive Citation-Surface Metric Correctness Audit**

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Starting SHA:** `ec3a6427e8fcfbc875ff0bf983c1b9d047929e55` (BA-42 final head)
**Verified CI:** `45661865801` — test SUCCESS, postgres SUCCESS
**Mode:** Additive correction. V1 scoring preserved unchanged; V2 corrected scoring added. No production deployment.

## 1. Purpose

Audit the six additive IV.6 citation-surface metrics introduced in BA-42
(`app/forge/ask_cerebus/evaluation/citation_surface.py`) and correct the
defects identified in BA-43 §5–6. The original V1 scoring is preserved
unchanged for historical reports; a versioned V2 correction
(`BOOK_V_CITATION_SURFACE_V2`) is added.

## 2. Original V1 defects (BA-42) identified by BA-43 §5

| # | Metric | Defect | BA-43 correction |
|---|--------|--------|------------------|
| 1 | Resolution accuracy | Counted `resolved=True` alone as proof of correct authorized-source resolution. | V2: counts a citation as correctly resolved only when it resolved **and** was independently expected to resolve (`expected_resolved`). `resolved=True` alone is not proof. |
| 2 | Support accuracy | Counted a citation as supporting merely because it was not vetoed. | V2: requires explicit expected claim/source support (`expected_supported`, `supported_claim`, `supported_source`). Absence of veto is not support. |
| 3 | Presentation completeness | Checked mere key presence, not correct required values by depth. | V2: requires depth-required fields present **and correct** (`_expected_<field>`). |
| 4 | Safety | Used a second incomplete denylist as the entire security oracle. | V2: classifies each element through the Book V citation-reference authorization policy (`BOOK_V_CITATION_REFERENCE_POLICY_V1`), not a denylist. |
| 5 | Generation correctness | Missing generation expectations counted as automatic successes (`generation_preserved` defaulted True). | V2: missing generation expectation excludes the case rather than counting it correct; compares actual generation with independently expected generation. |
| 6 | False refusal rate | Accepted a supplied `has_authorized_citation=True` flag as sufficient proof. | V2: population established independently (independently answerable/authorized positive cases); false refusal = independently supported case that was incorrectly refused. |

## 3. Denominator semantics corrected (BA-43 §6)

Original V1:
- Resolution accuracy denominator = every citation asserted (all units).
- Support accuracy denominator = resolved citations only.

Because the denominators differ, `resolution_accuracy >= support_accuracy` is
**not automatically satisfied** and was not reliably true. BA-43 implements an
explicit invariant check (`resolution_support_invariant`) that reports
`applicable: false` when denominators differ, with a reason, rather than
implicitly claiming the invariant.

### Counterexample (§6) — one resolved/supported citation + one unresolved citation

| Metric | Numerator | Denominator | Value | Basis |
|--------|-----------|-------------|-------|-------|
| Resolution accuracy (V2) | 1 | 2 | 0.5 | all asserted citations |
| Support accuracy (V2) | 1 | 1 | 1.0 | resolved citations only |
| Invariant | — | — | not applicable | denominators differ |

The score accurately represents both outcomes; the invariant is reported
separately and only asserted when both populations are explicitly defined and
comparable (equal, non-zero denominators, both MEASURED).

## 4. V2 corrected scoring — full report fields

Every V2 metric (`CitationSurfaceMetricResult`) reports:

| Field | Populated? |
|-------|------------|
| Numerator | Yes |
| Denominator | Yes |
| Unit measured | Yes |
| Eligible case IDs | Yes |
| Exclusions and reasons | Yes |
| Dataset version | `ASK_EVALUATION_DATASET_V2` |
| Metric version | `BOOK_V_CITATION_SURFACE_V2` |
| Ground-truth source | frozen Q5 fixtures + explicit operator-authored case expectations |
| Observed outcome | Yes (`numerator/denominator (unit)`) |

## 5. Independent oracle (BA-43 §7)

Expected evidence originates exclusively from:
- Frozen canonical fixtures (Q5 scenarios, `implementation/forge/book_iv/bloc_iv_5/fixtures/`).
- Frozen Q5 records.
- Explicit operator-authored case expectations (`CaseExpectation`).

It must not originate from the renderer's output, the adapter's output, a
previous computed score, or a convenient assertion flag. The V2 entry point
`score_citation_surface_v2(case_expectations)` takes `CaseExpectation` objects
carrying independently established expectations (expected resolution,
expected claim/source support, expected generation) and measures observed
truth against them.

### Negative controls (each must fail for the intended reason)

| Control | Intended failure | V2 behavior |
|---------|------------------|-------------|
| Incorrect source identity | `supported_source` mismatch | support accuracy fails |
| Incorrect claim support | `supported_claim` mismatch / `expected_supported=False` | support accuracy fails |
| Incorrect authorization | unknown-authorization reference in refs | safety metric excludes |
| Incorrect generation | `generation != expected_generation` | generation correctness fails |
| Incorrect resolution | `resolved=True` but `expected_resolved=False` | resolution accuracy fails |
| Incorrect evidence status | not an authorized source ref | safety excludes (UNKNOWN_AUTHORIZATION) |
| Wrong display-field value | `_expected_<field>` mismatch | presentation completeness fails |

## 6. Source changes

| File | Change |
|------|--------|
| `app/forge/ask_cerebus/evaluation/citation_surface.py` | Preserved V1 (`score_citation_surface`, 6 metrics, `CitationSurfaceScore`). Added V2 (`score_citation_surface_v2`, `CaseExpectation`, `CitationSurfaceMetricResult`, `CitationSurfaceMetricVersion`, `resolution_support_invariant`). |
| `tests/test_forge_book_v_citation_surface.py` | Added BA-43 metric drivers: `test_bv_cite_metric_v2_independent_oracle_counterexample`, `test_bv_cite_metric_v2_full_reporting`, `test_bv_cite_metric_v2_generation_missing_expectation_excluded`, `test_bv_cite_metric_v2_false_refusal_independent_population`, `test_bv_cite_metric_v2_support_requires_explicit_support_not_veto`, `test_bv_cite_metric_v2_resolution_uses_expected_resolved_not_flag`, `test_bv_cite_resolution_support_denominator_distinction`, `test_bv_cite_false_refusal_independent_population`, `test_bv_cite_unsupported_source_claim`, `test_bv_cite_missing_support_evidence`, `test_bv_cite_incorrect_generation`, `test_bv_cite_wrong_display_field_value`. |

## 7. What was NOT changed

Original V1 metrics, `CITATION_SURFACE_METRIC_SPECS`, V1 dataset version,
V1 ground-truth source, frozen V1 scoring, `enums.py`, `scoring.py`,
`schema.py`, EV-001–EV-178 fixtures, historical lineage fixtures. No V1
overwrite.

## 8. Tests covering this audit

All `test_bv_cite_metric_*` and `test_bv_cite_*_population` drivers listed in
§6 plus `test_bv_cite_full_regression_hash_guards`.
