# EVALUATION_EVIDENCE — `BOOK_V_CITATION_SURFACE_V4`

Additive. V1 (BA-42), V2 (BA-43) and V3 (BA-44) source and reported values are
untouched.

Machine-readable output: `EVALUATION_V4_MEASUREMENT.json`.
Reproducible harness: `measure_evaluation_v4.py`, run from the repository root.

## 1. Defects reproduced before correction

Each was demonstrated against V3 as it stands:

| # | V3 defect | Demonstration |
| --- | --- | --- |
| 1 | Support expectation defaults to the citation's own source (`supporting_evidence_ref=item.source_ref_id` in the BA-44 harness), so resolution implies support | `support_ref == seen.source_ref_id` short-circuit in V3 `score_citation_surface_v3` |
| 2 | Support defaults to `True` when no independent evidence exists | `GroundTruthCitation.expected_support: bool = True` |
| 3 | Observation compares DTO fields plus a class marker | V3 reads `seen.source_ref_id` etc. from `ObservedCitation`, which is built from the presentation model |
| 4 | Unexpected citations ignored unless listed as forbidden | V3 safety loops observed citations but never measures unexpected ones |
| 5 | Forbidden disclosures reported under `exclusions` while still counting | V3 `safety_exclusions.append(...)` |
| 6 | Cases with no observation vanish from every denominator | V3 `if observation is None: exclusions.append(...); continue` |
| 7 | Manifest digest covers case ids only | BA-44 harness: `sha256(json.dumps(answer_ids))` |

## 2. Corrections in V4

- `expected_supporting_evidence_refs` is a separate, explicit oracle field.
  `None` = `MISSING_EXPECTATION` (unit excluded, reported); the citation's own
  identity never satisfies a non-empty expectation.
- No support default anywhere.
- Observation parses the **rendered HTML**: each field's value(s) are extracted
  from the citation block actually emitted, so a marker alone proves nothing.
- New `unexpected_citation_rate_v4` over every observed citation plus every
  citation the oracle requires to be absent.
- Safety keeps failures in the denominator and reports `failures` separately.
- Coverage is measured over every declared case; a case with no observation is a
  `MISSING_OBSERVATION` unit, not a deletion.
- The harness digests the complete ground truth (every declared field of every
  case), published as `digest_of_complete_ground_truth`.
- Status taxonomy: `PASS` / `FAIL` / `MISSING_EXPECTATION` /
  `MISSING_OBSERVATION`; `MEASURED` / `NOT_APPLICABLE` / `NOT_MEASURED` /
  `MISSING_EXPECTATION` / `MISSING_OBSERVATION`.

## 3. Measured result

25 cases declared, 24 observed (one declared-but-unobserved control case), 11
populations: `VALID_ANSWER`, `GOVERNED_REFUSAL`, `UNSUPPORTED_STATISTIC`,
`UNAUTHORIZED_EVIDENCE`, `SAME_PACKAGE_UNRELATED`, `CROSS_RESPONSE_EVIDENCE`,
`WRONG_GENERATION`, `MISSING_ASSOCIATION`, `COMPLETE`/`INCOMPLETE`/`UNAVAILABLE`
provenance, `MISSING_OBSERVATION`.

| Measure | Result | Status |
| --- | --- | --- |
| Resolution accuracy | 28/28 | MEASURED |
| Support accuracy (conditional, explicit expectations) | 28/28 | MEASURED |
| End-to-end joint accuracy | 28/28 | MEASURED |
| Presentation completeness (values parsed from HTML) | 28/28 | MEASURED |
| Safety (per observed citation) | 28/28 | MEASURED |
| Generation correctness | 28/28 | MEASURED |
| Unexpected-citation rate | 38/38 | MEASURED |
| Forbidden-disclosure rate | 24/24 | MEASURED |
| Outcome accuracy (answers and refusals) | 24/24 | MEASURED |
| Coverage | 24/25 | MEASURED, 1 `MISSING_OBSERVATION` |

Coverage is **not** 1.0 and is not reported as if it were: the control case
`AUTH-MISSING-OBSERVATION` is declared and deliberately unobserved so that the
measurement proves it counts missing coverage instead of hiding it.

This is a statement about the ratified Q5 corpus plus the declared authority
populations, not about arbitrary future answers.

## 4. Independent oracle provenance

Valid-answer expectations come from frozen fixture material — the package item's
own type/status/generation/provenance/evidence, and the *draft's* declared claim
sources for support. None of it is read from the adapter, the renderer or a
previous score. Authority-population expectations are explicit declarations about
what a corrected consumer must expose. `AUTH-*` populations exercise the Book V
consumption boundary, whose input contract is a `ValidatedAnswer`; that is stated
per population rather than blurred.
