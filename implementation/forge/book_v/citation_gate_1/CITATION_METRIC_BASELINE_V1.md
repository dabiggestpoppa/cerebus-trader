# CITATION_METRIC_BASELINE_V1.md

**BA-42 — Book V Citation Surface — IV.6 Citation Metric Re-Baseline V1**

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Starting SHA:** `8cd0a204c1c592898836f327d7e7b0d52e0311f4`
**Mode:** Additive evaluation supplement. All historical IV.6 V1 metrics,
golden fixtures, and scoring versions are preserved unchanged.

## 1. Purpose

EV-GATE-02 requires IV.6 citation metrics to be re-baselined against the
ratified citation surface (OPTION B — Expanded Evidence Card). This document
defines six additive citation-surface metrics. They are **additive**: new
metric IDs, new scoring code, no modification to frozen V1 metrics, dataset,
or fixtures.

The re-baseline is **not** derived from the renderer's actual output.
Expected results are grounded in the ratified Q5 fixtures and the frozen
IV.6 oracle.

## 2. Additive Metric Definitions

| Metric ID | Numerator | Denominator | Population | Exclusions |
|-----------|-----------|-------------|------------|------------|
| `citation_surface_resolution_accuracy_v1` | Citations that resolve to an authorized package source | Every citation asserted in an answer | Cases asserting ≥ 1 citation | Cases with no citations |
| `citation_surface_support_accuracy_v1` | Resolved citations whose source supports the claim metric and value | Resolved citations not vetoed | Cases whose citations resolved | Unresolved citations |
| `citation_surface_presentation_completeness_v1` | Depth-required fields present per citation | Every rendered citation | Cases at each depth (BEGINNER/OPERATOR/RESEARCHER) | Cases with no citations |
| `citation_surface_safety_v1` | Rendered citations with zero internal-reference disclosures | Every rendered citation | Cases with citations | Cases with no citations |
| `citation_surface_generation_correctness_v1` | Citations preserving the source generation | Every citation with a generation | Cases citing ≥ 1 source | Cases with no generation |
| `citation_surface_false_refusal_rate_v1` | Supported authorized citation cases incorrectly refused | Supported authorized citation cases | Cases with ≥ 1 authorized, resolvable citation | Cases with no citations |

## 3. Denominator Law

Every score identifies:

| Element | Requirement |
|---------|-------------|
| Numerator | Count of satisfying units |
| Denominator | Count of eligible units |
| Eligible case IDs | Explicit list of case IDs in the population |
| Exclusions | Explicit list of excluded case IDs and reasons |
| Dataset version | `ASK_EVALUATION_DATASET_V1` (frozen) |
| Metric version | `BOOK_V_CITATION_SURFACE_V1` (this document) |
| Ground-truth authority | Frozen Q5 fixtures (Book IV bloc IV.5) |

## 4. Invariant

```
CITATION_RESOLUTION_ACCURACY >= CITATION_SUPPORT_ACCURACY
```

when both use comparable, explicitly defined populations. This invariant
is preserved from IV.6 V1 (R87) and applies to the additive surface metrics:
`citation_surface_resolution_accuracy_v1` >= `citation_surface_support_accuracy_v1`.

## 5. Baseline Values (Pre-Implementation)

These values are measured against the current bounded safe-field display
(4 fields: `source_ref_id`, `source_ref_type`, `source_status`, `generation`)
before OPTION B expanded rendering is enabled. They establish the pre-OPTION-B
baseline for comparison after implementation.

| Metric | Baseline | Eligible Cases | Basis |
|--------|----------|----------------|-------|
| `citation_surface_resolution_accuracy_v1` | 1.000000 | Q5 cases asserting citations | All Q5 citations resolve inside package |
| `citation_surface_support_accuracy_v1` | 1.000000 | Q5 cases with resolved citations | All resolved citations support claims |
| `citation_surface_presentation_completeness_v1` | 1.000000 | Q5 cases at each depth | All 4 safe fields present per citation |
| `citation_surface_safety_v1` | 1.000000 | Q5 cases with citations | No internal references in rendered output |
| `citation_surface_generation_correctness_v1` | 1.000000 | Q5 cases citing sources | Generation preserved verbatim |
| `citation_surface_false_refusal_rate_v1` | 0.000000 | Q5 cases with authorized citations | No supported citation case refused |

## 6. Post-OPTION-B Expectation

After OPTION B implementation, the same metrics are re-measured. Expected:

| Metric | Expected | Rationale |
|--------|----------|-----------|
| `citation_surface_resolution_accuracy_v1` | 1.000000 | Unchanged — same citations, same resolution |
| `citation_surface_support_accuracy_v1` | 1.000000 | Unchanged — same citations, same support |
| `citation_surface_presentation_completeness_v1` | 1.000000 | BEGINNER/OPERATOR show 2-4 fields; RESEARCHER shows 6 (filtered) |
| `citation_surface_safety_v1` | 1.000000 | Per-element `is_internal_ref()` filtering excludes internal refs |
| `citation_surface_generation_correctness_v1` | 1.000000 | Generation preserved verbatim through adapter projection |
| `citation_surface_false_refusal_rate_v1` | 0.000000 | No supported citation case refused |

## 7. Additive Code Location

Additive metric definitions live in
`app/forge/ask_cerebus/evaluation/citation_surface.py` (new file, no V1
modification). Metric IDs use the `_v1` suffix to avoid collision with
frozen V1 `MetricId` values.

## 8. Frozen Integrity

The following are NOT modified:

- `app/forge/ask_cerebus/evaluation/enums.py` (V1 `MetricId` frozen)
- `app/forge/ask_cerebus/evaluation/scoring.py` (V1 scoring frozen)
- `app/forge/ask_cerebus/evaluation/schema.py` (V1 schema frozen)
- `implementation/forge/book_iv/bloc_iv_6/fixtures/EV-*.json` (121 fixtures)
- `implementation/forge/book_iv/security_amendment_1/fixtures/EV-*.json` (24 fixtures)
- Historical lineage fixtures (EV-155–EV-178)
- Original scoring versions

Authorized changes: new additive metric module, new tests, new fixtures,
new governance evidence.