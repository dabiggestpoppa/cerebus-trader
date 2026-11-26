# ACCEPTANCE.md

**BA-43 — Book V Citation Security & Metric Integrity Repair — Acceptance**

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Starting SHA:** `ec3a6427e8fcfbc875ff0bf983c1b9d047929e55` (BA-42 final head)
**Verified CI:** `45661865801` — test SUCCESS, postgres SUCCESS
**Mode:** Bounded implementation, acceptance and supplemental ratification. Book IV frozen. No production deployment.

## 1. Acceptance test inventory

The exact number of tests is derived from implementation coverage (§8 of the BA-43 rung). All tests are in
`tests/test_forge_book_v_citation_surface.py` (53 total: 26 BA-42 drivers preserved + 27 BA-43 drivers added).
No placeholders, assertion-free drivers, skips, or xfails.

### BA-42 drivers preserved (26)

| # | Test | Requirement |
|---|------|-------------|
| 1 | `test_bv_citation_renderer` | BV-F2-02 |
| 2 | `test_bv_citation_spec_ratified` | BV-F3-01 |
| 3 | `test_bv_cite_valid_single` | BV-CITE-01 |
| 4 | `test_bv_cite_valid_multiple` | BV-CITE-02 |
| 5 | `test_bv_cite_historical_source` | BV-CITE-03 |
| 6 | `test_bv_cite_unsupported_statistic` | BV-CITE-04 |
| 7 | `test_bv_cite_unresolvable` | BV-CITE-05 |
| 8 | `test_bv_cite_unauthorized` | BV-CITE-06 |
| 9 | `test_bv_cite_nc_01` | BV-CITE-NC-01 |
| 10 | `test_bv_cite_nc_02` | BV-CITE-NC-02 |
| 11 | `test_bv_cite_nc_03` | BV-CITE-NC-03 |
| 12 | `test_bv_cite_safety_internal_provenance_ids` | Safety |
| 13 | `test_bv_cite_safety_internal_evidence_ids` | Safety |
| 14 | `test_bv_cite_safety_object_id_tokens` | Safety (corrected: claim_id/evidence_id excluded) |
| 15 | `test_bv_cite_safety_path_and_sql_refs` | Safety |
| 16 | `test_bv_cite_safety_traceback_token` | Safety |
| 17 | `test_bv_cite_safety_empty_arrays_valid` | Safety |
| 18 | `test_bv_cite_depth_beginner_fields` | Depth-aware |
| 19 | `test_bv_cite_depth_operator_fields` | Depth-aware |
| 20 | `test_bv_cite_depth_researcher_fields` | Depth-aware |
| 21 | `test_bv_cite_depth_invalid_rejected` | Depth-aware |
| 22 | `test_bv_cite_refusal_preserved` | Refusal |
| 23 | `test_bv_cite_deterministic_rendering` | Determinism |
| 24 | `test_bv_cite_metric_baseline_importable` | IV.6 V1 |
| 25 | `test_bv_cite_metric_baseline_scoring` | IV.6 V1 |
| 26 | `test_bv_cite_metric_internal_ref_excluded` | IV.6 V1 |

### BA-43 drivers added (27)

| # | Test | Requirement |
|---|------|-------------|
| 27 | `test_bv_cite_safety_unknown_authorization_excluded` | §8.5 unknown authorization |
| 28 | `test_bv_cite_safety_malformed_excluded` | §8 malformed |
| 29 | `test_bv_cite_safety_policy_classifications` | §3 reference-policy matrix |
| 30 | `test_bv_cite_depth_researcher_internal_refs_excluded_in_html` | §7 direct-renderer safety |
| 31 | `test_bv_cite_safety_direct_renderer_bypassed` | §7 direct-renderer safety |
| 32 | `test_bv_cite_safety_html_escaping` | §8 HTML escaping |
| 33 | `test_bv_cite_safety_multiple_citation_ordering` | §8 multiple citation ordering |
| 34 | `test_bv_cite_safety_generation_preserved` | §8 citation generation preservation |
| 35 | `test_bv_cite_safety_historical_source_integrity` | §8 historical-source integrity |
| 36 | `test_bv_cite_unsupported_source_claim` | §8 unsupported source claim |
| 37 | `test_bv_cite_missing_support_evidence` | §8 missing support evidence |
| 38 | `test_bv_cite_incorrect_generation` | §8 incorrect generation |
| 39 | `test_bv_cite_wrong_display_field_value` | §8 wrong display-field value |
| 40 | `test_bv_cite_resolution_support_denominator_distinction` | §8 resolution/support denominator distinction |
| 41 | `test_bv_cite_false_refusal_independent_population` | §8 independently established false-refusal population |
| 42 | `test_bv_cite_metric_v2_independent_oracle_counterexample` | §5–6 counterexample + independent oracle |
| 43 | `test_bv_cite_metric_v2_full_reporting` | §6 full metric reporting |
| 44 | `test_bv_cite_metric_v2_generation_missing_expectation_excluded` | §5 missing generation expectation |
| 45 | `test_bv_cite_metric_v2_false_refusal_independent_population` | §5 false-refusal not a flag |
| 46 | `test_bv_cite_metric_v2_support_requires_explicit_support_not_veto` | §5 explicit support required |
| 47 | `test_bv_cite_metric_v2_resolution_uses_expected_resolved_not_flag` | §5 resolved=True not proof |
| 48 | `test_bv_cite_researcher_only_safe_provenance_fields` | §8.19 Researcher-only safe provenance fields |
| 49 | `test_bv_cite_beginner_operator_field_restrictions` | §8.20 Beginner/Operator field restrictions |
| 50 | `test_bv_cite_six_refusal_codes_preserved` | §8.21 six refusal-code preservation |
| 51 | `test_bv_cite_golden_reproducibility` | §8.22 existing golden reproducibility |
| 52 | `test_bv_cite_frozen_book_iv_integrity` | §8.23 frozen Book IV integrity |
| 53 | `test_bv_cite_full_regression_hash_guards` | §8.24 full regression and hash guards |

## 2. Cross-cutting drivers (Book V presentation/UI)

`tests/test_forge_book_v_presentation.py` and `tests/test_forge_book_v_ui.py`
continue to cover BV-F1-01..BV-F1-10, BV-F2-01, BV-F2-03, the six refusal
codes, deterministic replay, no historical-to-current promotion, and no
refusal-to-answer conversion. `tests/test_forge_book_v_golden.py` and
`tests/test_forge_book_v_adversarial.py` cover the golden/hash-guard and
adversarial boundary suites.

## 3. Measured results

| Suite | Result |
|-------|--------|
| BA-43 citation surface drivers (`test_forge_book_v_citation_surface.py`) | 53 passed, 0 failed |
| All Book V tests (presentation/UI/golden/adversarial/citation surface) | 143 passed, 0 failed |
| Full repository regression | 2840 passed, 29 skipped, 0 failed |
| BA-39 golden/adversarial tests | Included above, passed |
| IV.5 / IV.6 acceptance suites | Included above, passed |
| Security Amendment 1 | Included above, passed |
| Historical Lineage Amendment 1 | Included above, passed |
| Canonical hash guards | Included above, passed |
| Golden fixture reproduction | Included above, passed |
| PostgreSQL compatibility checks | Included above (postgres job SUCCESS) |

## 4. Frozen integrity verified

- Book I canonical sources: unmodified.
- Book II authorization: unmodified.
- Book III intelligence: unmodified.
- IV.1–IV.5 implementation: unmodified (`is_internal_ref()`, `CITATION_OUTSIDE_PACKAGE`, `citations.py::render()` untouched).
- Original IV.6 oracle/scoring: unmodified (V1 preserved in `citation_surface.py`).
- Q1–Q5 fixtures: unmodified.
- EV-001–EV-178: unmodified.
- Answer/refusal identities: unmodified.
- Routes: unmodified.
- Migrations: unmodified.
- Provider configuration: unmodified.

Authorized changes limited to Book V citation safety, additive IV.6 scoring
correction, tests, and new evidence documents (see `REFERENCE_SAFETY_REPAIR.md`
§5 and `METRIC_CORRECTNESS_AUDIT.md` §6).

## 5. Non-acceptance conditions (none violated)

Per `BOOK_V_CITATION_SURFACE_CONTRACT_V1.md` §10: no INTERNAL-ONLY field
exposed; no provenance invented; `is_internal_ref()` / `CITATION_OUTSIDE_PACKAGE`
not weakened; provenance/evidence refs filtered per-element; no interactive
expansion, provider call, entitlement escalation, or source lookup; no Book IV
regression. All verified by the drivers above.
