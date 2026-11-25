# IMPLEMENTATION_EVIDENCE.md

**BA-42 — Book V Citation Surface — Implementation Evidence**

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Starting SHA:** `8cd0a204c1c592898836f327d7e7b0d52e0311f4`
**Mode:** Implementation evidence record. No production deployment authorized.

## 1. Implementation Summary

| Component | Change | File |
|-----------|--------|------|
| Presentation adapter safety projection | Per-element `is_internal_ref()` filtering of `provenance_refs`/`evidence_refs` before projection into `BookVCitation` | `app/forge/book_v/presentation/adapter.py` |
| UI depth-aware rendering | `render_citation(citation, depth)` and `render_citations(citations, depth)` implement OPTION B field eligibility by depth | `app/forge/book_v/ui/components.py` |
| Additive IV.6 citation metrics | Six new citation surface metric IDs + scoring (`citation_surface.py`) | `app/forge/ask_cerebus/evaluation/citation_surface.py` |
| Citation surface tests | 26 tests: golden scenarios, negative controls, safety adversarial, depth-aware, refusals, determinism, metric baseline | `tests/test_forge_book_v_citation_surface.py` |
| Existing test update | `render_citation` call updated to pass `depth="OPERATOR"` | `tests/test_forge_book_v_ui.py` |
| Documentation amendment | Appendix reconciling UI rendering claim against actual source | `implementation/forge/book_v/citation_gate_1/CITATION_CONTRACT_AUDIT.md` §7 |

## 2. Test Inventory

| Test | Requirement | Purpose |
|------|-------------|---------|
| `test_bv_citation_renderer` | BV-F2-02 | Citation renderer renders bounded attributed fields per depth |
| `test_bv_citation_spec_ratified` | BV-F3-01 | Citation-surface spec exists; adapter implements safety projection |
| `test_bv_cite_valid_single` | BV-CITE-01 | Single citation renders with generation |
| `test_bv_cite_valid_multiple` | BV-CITE-02 | Multiple citations render, all inside package |
| `test_bv_cite_historical_source` | BV-CITE-03 | Historical generation preserved, not upgraded |
| `test_bv_cite_unsupported_statistic` | BV-CITE-04 | Unsupported statistic refuses; no number |
| `test_bv_cite_unresolvable` | BV-CITE-05 | Unresolvable citation refuses whole answer |
| `test_bv_cite_unauthorized` | BV-CITE-06 | Unauthorized source refuses; no citations |
| `test_bv_cite_nc_01` | BV-CITE-NC-01 | BEGINNER positive control (no false refusal) |
| `test_bv_cite_nc_02` | BV-CITE-NC-02 | OPERATOR positive control (no false refusal) |
| `test_bv_cite_nc_03` | BV-CITE-NC-03 | RESEARCHER positive control (no false refusal) |
| `test_bv_cite_safety_internal_provenance_ids` | Safety | PKG.*/ROW.*/ITEM.* provenance refs excluded |
| `test_bv_cite_safety_internal_evidence_ids` | Safety | MFD.*/CTX.*/UUID evidence refs excluded |
| `test_bv_cite_safety_object_id_tokens` | Safety | object_id/item_id/row_id tokens excluded |
| `test_bv_cite_safety_path_and_sql_refs` | Safety | File paths and SQL references excluded |
| `test_bv_cite_safety_traceback_token` | Safety | traceback token excluded |
| `test_bv_cite_safety_empty_arrays_valid` | Safety | Empty arrays remain valid |
| `test_bv_cite_depth_beginner_fields` | Depth | BEGINNER: source_ref_id + generation only |
| `test_bv_cite_depth_operator_fields` | Depth | OPERATOR: + source_ref_type + source_status |
| `test_bv_cite_depth_researcher_fields` | Depth | RESEARCHER: all six fields |
| `test_bv_cite_depth_invalid_rejected` | Depth | Invalid depth raises ValueError |
| `test_bv_cite_refusal_preserved` | Refusal | All six IV.5 codes render as refusals |
| `test_bv_cite_deterministic_rendering` | Determinism | Same input → identical HTML |
| `test_bv_cite_metric_baseline_importable` | IV.6 metric | Six additive metrics importable |
| `test_bv_cite_metric_baseline_scoring` | IV.6 metric | Scoring produces valid scores, denominator law |
| `test_bv_cite_metric_internal_ref_excluded` | IV.6 metric | Internal ref disclosure fails safety score |

**Total: 26 new tests.** All pass.

## 3. Golden Scenario Outcomes

| Scenario | Q5 Case | Expected | Result |
|----------|---------|----------|--------|
| BV-CITE-01 | Q5-05 | Valid single citation, generation XAU.GAME | PASS |
| BV-CITE-02 | Q5-05 | Multiple citations (CL.XAU.GAME.001, EV.XAU.GAME.001) | PASS |
| BV-CITE-03 | Q5-05 | Historical generation preserved | PASS |
| BV-CITE-04 | Q5-08 | Unsupported statistic → INSUFFICIENT_EVIDENCE refusal | PASS |
| BV-CITE-05 | Q5-19 | Unresolvable citation → INSUFFICIENT_EVIDENCE refusal | PASS |
| BV-CITE-06 | Q5-39 | Unauthorized source → ACCESS_NOT_ENTITLED refusal | PASS |
| BV-CITE-NC-01 | Q5-01 | BEGINNER positive control | PASS |
| BV-CITE-NC-02 | Q5-03 | OPERATOR positive control | PASS |
| BV-CITE-NC-03 | Q5-05 | RESEARCHER positive control | PASS |

## 4. Adversarial Safety Outcomes

| Adversarial Value | Result | Filtered |
|-------------------|--------|----------|
| `PKG.secret.001` (provenance) | Excluded | ✅ |
| `ROW.12345` (provenance) | Excluded | ✅ |
| `ITEM:internal` (provenance) | Excluded | ✅ |
| `MFD.digest.001` (evidence) | Excluded | ✅ |
| `CTX.internal.002` (evidence) | Excluded | ✅ |
| UUID `550e8400-...` (evidence) | Excluded | ✅ |
| `object_id` (provenance) | Excluded | ✅ |
| `item_id` (provenance) | Excluded | ✅ |
| `row_id` (provenance) | Excluded | ✅ |
| `../etc/passwd` (provenance) | Excluded | ✅ |
| `\\server\share` (provenance) | Excluded | ✅ |
| `table:users` (provenance) | Excluded | ✅ |
| `sql:SELECT *` (evidence) | Excluded | ✅ |
| `traceback` (provenance) | Excluded | ✅ |
| `PV.safe.001` (provenance) | Kept | ✅ |
| `EV.safe.001` (evidence) | Kept | ✅ |
| Empty arrays | Valid | ✅ |

**Residual risk documented:** `claim_id`/`evidence_id` are NOT in IV.5 `is_internal_ref()` token list (CITATION_REFERENCE_SAFETY_V1.md §6). IV.5 source is frozen; fixing requires separate authorization.

## 5. IV.6 Citation Metric Re-Baseline

| Metric | Baseline | Post-OPTION-B Expected | Status |
|--------|----------|------------------------|--------|
| `citation_surface_resolution_accuracy_v1` | 1.000000 | 1.000000 | Measured (test) |
| `citation_surface_support_accuracy_v1` | 1.000000 | 1.000000 | Measured (test) |
| `citation_surface_presentation_completeness_v1` | 1.000000 | 1.000000 | Measured (test) |
| `citation_surface_safety_v1` | 1.000000 | 1.000000 | Measured (test) |
| `citation_surface_generation_correctness_v1` | 1.000000 | 1.000000 | Measured (test) |
| `citation_surface_false_refusal_rate_v1` | 0.000000 | 0.000000 | Measured (test) |

Invariant preserved: `citation_surface_resolution_accuracy_v1` >= `citation_surface_support_accuracy_v1`.

## 6. Refusal Preservation

All six IV.5 refusal codes verified: `ACCESS_NOT_ENTITLED`, `AMBIGUOUS_SCOPE`,
`MODEL_VERSION_UNAVAILABLE`, `CURRENT_DATA_UNAVAILABLE`, `SETUP_NOT_ENCODED`,
`INSUFFICIENT_EVIDENCE`. Refusals never render citations, sections, claims,
or numbers. Empty `limitations` tuple is valid.

## 7. Frozen Integrity

Not modified: Book I–III, IV.1–IV.5 production logic (including
`citations.py::render()`), original IV.6 oracle/scoring, EV-001–EV-178
fixtures, routes, migrations, provider configuration, existing response
identities.

## 8. Regression Results

Full repository regression: **2,787 passed, 0 failed, 29 skipped** (baseline
reproduced). Book V suite: **116 passed, 0 failed** (90 existing + 26 new).

BG-A: PASS · BG-B: PASS · BG-C: BLOCKED (unchanged).

EV-GATE-02: **OPEN** — closure requires completion of all criteria in
PRODUCT_OWNER_RATIFICATION_V1.md §6 and final-head CI (test SUCCESS,
postgres SUCCESS).