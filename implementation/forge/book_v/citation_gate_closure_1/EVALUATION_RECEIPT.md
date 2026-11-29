# EVALUATION_RECEIPT — EV-GATE-02 — Evaluation V4 Measured Results (Reproduced)

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Gate:** `EV-GATE-02` — IV.5 public citation presentation contract (R26 of IV.5)
**Directive:** GLX FORGE — BUILD AGENT #46, Phase 6 — reproduce BA-45's measured V4 results from its committed harness; preserve V1–V4 historical measurements; no new evaluation version.

## 1. Method

BA-45's committed harness `implementation/forge/book_iv/citation_authority_amendment_1/measure_evaluation_v4.py` was executed against the committed implementation at final HEAD. The harness:

- Declares ground truth independently (from frozen Book IV Q5 fixture material plus explicit declarations for the negative and authority-specific populations) — never read from the adapter, renderer, or a previous score.
- Observes values parsed from the HTML the Book V presentation adapter and UI renderer actually emitted.
- Scores with `app/forge/ask_cerebus/evaluation/citation_surface_v4.py` (V4).

Output was compared field-for-field against the committed `implementation/forge/book_iv/citation_authority_amendment_1/EVALUATION_V4_MEASUREMENT.json`.

## 2. Reproduction result

| Check | Result |
|-------|--------|
| Harness exit code | 0 |
| `cases_declared` | 25 |
| `cases_observed` | 24 |
| Ground-truth digest match | `sha256:005cf1811e9b29026ab0e88e24fdf31ca2271ce405c0bc5715712d27d12e4d12` — MATCH |
| Metric IDs match committed set | Yes (10 metrics) |
| All metrics identical (numerator/denominator/value/status/unit verdicts) | Yes — byte-identical |
| No new evaluation version introduced | Yes (`BOOK_V_CITATION_SURFACE_V4` final; V1–V3 preserved) |

## 3. Measured V4 results

| Metric ID | Numerator | Denominator | Value | Status | Population |
|-----------|-----------|-------------|-------|--------|------------|
| `citation_surface_resolution_accuracy_v4` | 28 | 28 | 1.0 | MEASURED | every independently expected citation resolved to that source |
| `citation_surface_support_accuracy_v4` | 28 | 28 | 1.0 | MEASURED | expected supporting evidence reached the consumer |
| `citation_surface_end_to_end_accuracy_v4` | 28 | 28 | 1.0 | MEASURED | expected citation resolved AND separately supported |
| `citation_surface_presentation_completeness_v4` | 28 | 28 | 1.0 | MEASURED | depth-required values parsed from HTML equal the expectation |
| `citation_surface_safety_v4` | 28 | 28 | 1.0 | MEASURED | observed citation inside its authorized nested surface |
| `citation_surface_generation_correctness_v4` | 28 | 28 | 1.0 | MEASURED | rendered generation equals the independent expectation |
| `citation_surface_unexpected_citation_rate_v4` | 38 | 38 | 1.0 | MEASURED | no unexpected citation reached the consumer |
| `citation_surface_forbidden_disclosure_rate_v4` | 24 | 24 | 1.0 | MEASURED | no forbidden reference or internal token in the consumer surface |
| `citation_surface_outcome_accuracy_v4` | 24 | 24 | 1.0 | MEASURED | observed outcome matches the independently expected outcome |
| `citation_surface_coverage_v4` | 24 | 25 | 0.96 | MEASURED | ground-truth case produced an observation |

Coverage is 24/25 (0.96) because `AUTH-MISSING-OBSERVATION` is declared but deliberately never observed — coverage counts it as missing coverage, never drops it. All other units PASS; there are no failures.

## 4. Populations verified (independent, not inferred)

| Population | What it confirms |
|------------|-----------------|
| `VALID_ANSWER` / `GOVERNED_REFUSAL` | Whole IV.5 → Book V path; expected outcome matches |
| `CROSS_RESPONSE_EVIDENCE` | Authority transplant refused (foreign records not consumed) |
| `MISSING_ASSOCIATION` | Missing authority → no claim support (legacy, no completeness claim) |
| `SAME_PACKAGE_UNRELATED` | Same package ≠ claim support |
| `UNAUTHORIZED_EVIDENCE` | Unverified nested evidence not exposed; provenance state not rewritten |
| `WRONG_GENERATION` | Cross-generation substitution refused; substituted generation forbidden |
| `INCOMPLETE_PROVENANCE` | Withheld elements reported; `INCOMPLETE` not silently promoted |
| `UNAVAILABLE_PROVENANCE` | No declared nested material → `UNAVAILABLE` |
| `UNSUPPORTED_STATISTIC` | Unsupported statistic → governed refusal, not a fabricated answer |
| `MISSING_OBSERVATION` | Declared-but-unobserved case counted as missing coverage |

## 5. Key invariants confirmed

- Expected and observed populations remain independent (ground truth never derived from system output).
- Claim support is not inferred from source identity alone (same-package and cross-response cases resolved separately).
- Unexpected citations are detected (`unexpected_citation_rate`, `forbidden_disclosure_rate`).
- Missing observations are reported (`coverage_v4` = 24/25 with explicit `MISSING_OBSERVATION`).
- Actual rendered values are examined (observation is parsed from emitted HTML, not the DTO).
- Forbidden disclosures fail the relevant measurement (`forbidden_disclosure_rate_v4` denominator: every observed case; a leak is a failure, not an exclusion).
- Exclusions have explicit reasons (units with no independent expectation are `NOT_APPLICABLE`, never automatic passes).

## 6. No metric expansion

No new metric version (Evaluation V5) and no new metric id introduced. V4 remains final and reproducible; V1–V3 historical measurements preserved. Per BA-46/BA-47, a new scoring version is justified only by a demonstrated scoring defect; none was found.
