# BA-44 — Acceptance

## 1. Required acceptance inventory (Phase 7)

All twenty-four required drivers exist with exact names, each containing real
behavioral assertions. No skips, no xfails, no placeholders, no
assertion-free driver.

| # | Required item | Driver |
| --- | --- | --- |
| 1 | Q5 global-membership cross-response defect | `test_bv_auth_q5_global_membership_cross_response_defect` |
| 2 | No runtime import of Q5 fixtures | `test_bv_auth_no_runtime_q5_fixture_import` |
| 3 | Per-answer authorization | `test_bv_auth_per_answer_authorization` |
| 4 | Unauthorized nested citation exclusion | `test_bv_auth_unauthorized_nested_citation_excluded` |
| 5 | Wrong-generation reference rejection | `test_bv_auth_wrong_generation_reference_rejected` |
| 6 | New valid primary citation independent of fixture inventory | `test_bv_auth_new_valid_primary_citation_independent_of_fixture_inventory` |
| 7 | Direct primary citation rejection without authority | `test_bv_auth_direct_primary_citation_without_authority_rejected` |
| 8 | Internal reference rejection | `test_bv_auth_internal_reference_rejected` |
| 9 | `claim_id` and `evidence_id` rejection | `test_bv_auth_claim_id_and_evidence_id_rejected` |
| 10 | Legacy helper correction | `test_bv_auth_legacy_helper_corrected` |
| 11 | Safe primary citation positive controls | `test_bv_auth_safe_primary_citation_positive_controls` |
| 12 | Safe nested reference positive controls (independently authorized) | `test_bv_auth_safe_nested_reference_positive_controls` |
| 13 | Option B depth behavior | `test_bv_auth_option_b_depth_behavior_retained` |
| 14 | Six refusal-code preservation | `test_bv_auth_six_refusal_codes_preserved` |
| 15 | Actual HTML escaping | `test_bv_auth_actual_html_escaping` |
| 16 | Ground-truth and observation independence | `test_bv_auth_ground_truth_and_observation_independence` |
| 17 | Wrong observed source | `test_bv_auth_eval_v3_wrong_observed_source` |
| 18 | Unsupported observed claim | `test_bv_auth_eval_v3_unsupported_observed_claim` |
| 19 | Incorrect displayed value | `test_bv_auth_eval_v3_incorrect_displayed_value` |
| 20 | Incorrect generation | `test_bv_auth_eval_v3_incorrect_generation` |
| 21 | Unsupported positive case excluded from false-refusal population | `test_bv_auth_eval_v3_unsupported_positive_excluded_from_false_refusal` |
| 22 | Resolution / support denominator counterexample | `test_bv_auth_eval_v3_resolution_support_denominator_counterexample` |
| 23 | Historical Q5 golden reproducibility | `test_bv_auth_q5_golden_reproducibility` |
| 24 | Frozen upstream integrity | `test_bv_auth_frozen_upstream_integrity` |

Location: `tests/test_forge_book_v_runtime_citation_authority.py`.
Item 1 is additionally preserved as the reproduction driver in
`tests/test_forge_book_v_citation_authority_repro.py` from the first commit of
the ladder (removed once item 1 landed permanently in the acceptance file).

## 2. Phase 5 cross-response and generation cases

| Case | Driver |
| --- | --- |
| Two independent answers, two authorized sets, shared namespace | `test_bv_auth_per_answer_authorization` |
| Reference authorized only for answer A, introduced into answer B | `test_bv_auth_per_answer_authorization`, item 1 |
| Authorized primary but unauthorized nested provenance | `test_bv_auth_unauthorized_nested_citation_excluded` |
| Matching reference id with the wrong generation | `test_bv_auth_wrong_generation_reference_rejected` |
| Unrecognized but well-formed future reference | `test_bv_auth_new_valid_primary_citation_independent_of_fixture_inventory` |
| Internal primary passed to the direct renderer | `test_bv_auth_direct_primary_citation_without_authority_rejected`, `test_bv_auth_internal_reference_rejected` |
| Refusals remain refusals | `test_bv_auth_six_refusal_codes_preserved` |

No problem is solved by globally allowing or globally denying citations: only
the primary validated citation is projected as a primary, and nested metadata
is judged element by element.

## 3. Historical expectations updated (and why)

Three historical drivers encoded the defect and were corrected, not weakened:

1. `test_bv_cite_safety_policy_classifications` previously called
   `classify_reference(ref)` with no surface and expected fixture members to be
   `SAFE_AUTHORIZED`. It now declares an explicit surface, keeps the same
   internal/unknown/malformed matrix, and additionally asserts that a
   classification without a surface fails closed.
2. Direct-renderer drivers (`_make_citation` → `render_citation`) assumed a
   hand-built citation rendered. They now obtain the citation through the
   adapter boundary, which is the only place authority exists; the
   previously-bypassing path is asserted to fail closed in
   `test_bv_cite_safety_direct_renderer_bypassed`.
3. Synthetic nested-reference drivers assumed a global corpus authorized their
   nested references. They now declare those references as identities of the
   answer under test, which is the corrected authorization basis; every
   internal/unknown exclusion assertion is unchanged and strengthened to exact
   array equality in several cases.

No expectation was relaxed to obtain a green suite. `Option B` depth fields,
refusal behavior, escaping, Q5 goldens and contract versions are asserted
exactly as before.

## 4. Regression

Measured, not forecast:

- Full repository regression: **2,865 passed / 0 failed / 29 skipped**
  (`python -m pytest tests -q`).
- Starting baseline: 2,841 passed / 0 failed / 29 skipped.
- Delta: +24 drivers (the twenty-four acceptance items); no test removed, no
  skip added.
- Book V suites: citation surface (BA-42/BA-43, 55 drivers), UI, golden,
  presentation, adversarial, and the BA-44 acceptance file all green.
- IV.5, IV.6, BA-38/39/40 Book V suites, security amendments, historical
  lineage and canonical hash guards green.
- Evaluation V3 measurement: 15/15 resolution, 15/15 support, 15/15 joint,
  15/15 presentation, 15/15 safety, 15/15 generation, 0/10 false refusal
  (see `EVALUATION_V3.md`).

## 5. Frozen integrity

`test_bv_auth_frozen_upstream_integrity` asserts an empty `git diff` against
HEAD for Book I, Book II, Book III, Book IV, `app/forge/ask_cerebus/answer`,
`app/forge/ask_cerebus/context`, `app/forge/ask_cerebus/llm_gateway` and
`app/forge/service/routes.py`, and asserts no Book VI/VII implementation and no
`ASK_ANSWER_CONTRACT_V2` / `refusal_limitations` were introduced. The canonical
hash guards and the market-data pins remain green.

## 6. Entry points audited

| Entry point | Boundary |
| --- | --- |
| `PresentationAdapter.present()` | accepts only IV.5 `ValidatedAnswer` / `GovernedAnswerRefusal`; derives the surface from the DTO |
| `PresentationAdapter._present_answer()` | projects only authorized citations; mints one authorization per citation |
| `render_citation()` | requires a valid minted authorization; otherwise unavailable state |
| `render_citations()` | per-citation through the same path; container preserved |
| `render_interface_response()` | dispatches only on outcome; refusals never render citations |
| `render_validated_answer()` | uses adapter-produced citations only |
| `_safe_ref_array()` / `_authorized_ref_array()` | removed |
