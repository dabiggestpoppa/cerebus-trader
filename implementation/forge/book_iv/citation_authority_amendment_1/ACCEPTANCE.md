# ACCEPTANCE — BA-45

Suite: `tests/test_forge_book_iv_citation_authority_amendment.py` (32 drivers, no
skips, no xfails, no assertion-free tests, no fixture-driven runtime
authorization).

| # | Requirement (§8) | Driver |
| --- | --- | --- |
| 1 | Valid claim→citation→evidence association | `test_ba45_valid_claim_citation_evidence_association` |
| 2 | Safe supporting evidence not separately cited | `test_ba45_supporting_evidence_not_separately_cited` |
| 3 | Same-package unrelated evidence rejection | `test_ba45_same_package_unrelated_evidence_is_not_support` |
| 4 | Cross-response evidence rejection | `test_ba45_cross_response_authority_rejected` |
| 5 | Wrong-generation evidence rejection | `test_ba45_wrong_generation_evidence_rejected` |
| 6 | Internal nested provenance rejection | `test_ba45_internal_nested_provenance_rejected` |
| 7 | Protected evidence exposure rejection | `test_ba45_protected_evidence_exposure_rejected` |
| 8 | Unauthorized source rejection | `test_ba45_unauthorized_source_rejected` |
| 9 | Missing association fails closed | `test_ba45_missing_association_fails_closed` |
| 10 | Identity digest semantics accurate | `test_ba45_identity_digest_semantics_preserved` |
| 11 | Legacy V1 payload compatibility | `test_ba45_legacy_v1_payload_compatibility` |
| 12 | Original answer identity preservation | `test_ba45_original_answer_identity_preserved` |
| 13 | Six refusal-code preservation | `test_ba45_six_refusal_codes_preserved` |
| 14 | F-07a semantics preservation | `test_ba45_f07a_semantics_preserved` |
| 15 | Beginner depth | `test_ba45_beginner_depth` |
| 16 | Operator depth | `test_ba45_operator_depth` |
| 17 | Researcher depth | `test_ba45_researcher_depth` |
| 18 | Provenance-completeness indicator | `test_ba45_provenance_completeness_indicator` |
| 19 | Authorization transplant between responses | `test_ba45_authorization_transplant_between_responses` |
| 20 | Source-type mutation rejection | `test_ba45_source_type_mutation_rejected` |
| 21 | Source-status mutation rejection | `test_ba45_source_status_mutation_rejected` |
| 22 | Nested-reference mutation rejection | `test_ba45_nested_reference_mutation_rejected` |
| 23 | Actual rendered value verification | `test_ba45_actual_rendered_value_verification` |
| 24 | Unexpected citation detected | `test_ba45_unexpected_citation_detected` |
| 25 | Missing observation detected | `test_ba45_missing_observation_detected` |
| 26 | Independent evidence-support negative control | `test_ba45_independent_evidence_support_negative_control` |
| 27 | Consumer-surface leakage detected | `test_ba45_consumer_surface_leakage_detected` |
| 28 | Metric denominator correctness | `test_ba45_metric_denominator_correctness` |
| 29 | Frozen fixture integrity | `test_ba45_frozen_fixture_and_hash_pin_integrity` |
| 30 | Deterministic replay | `test_ba45_deterministic_replay` |

Additional drivers required by the actual contract:

| Requirement | Driver |
| --- | --- |
| A response without an identity authorizes nothing | `test_ba45_authorization_requires_answer_identity` |
| Authority never reaches the consumer payload as a raw object | `test_ba45_authority_is_not_serialized_into_presentation_payload` |

## Negative controls (the metrics must be able to fail)

Drivers 24–28 each score a deliberately good observation and a deliberately
defective one:

- unexpected citation: 2 observed / 1 expected → 0.5, then 1.0 when declared;
- missing observation: coverage 1/2 with `missing_observations == ("Q5-ABSENT",)`;
- support: an unsatisfied expectation gives 0.0 while resolution stays 1.0, and a
  *missing* expectation yields denominator 0 with `MISSING_EXPECTATION` — never a
  silent pass;
- leakage: a forbidden reference appended to the observed surface turns the
  disclosure measure to 0.0 while the unit stays in the denominator;
- denominators: resolution 1/2, support 1/1, joint 1/2 over unlike populations.

## Historical drivers reconciled (governed, minimal)

| Driver | Change | Why |
| --- | --- | --- |
| `test_bv_auth_frozen_upstream_integrity` | Compares against the pinned `fbf220a` baseline instead of the working tree, and enumerates the authorized IV.5 files | §9: a clean tree is not proof; the blank path `app/forge/ask_cerebus/answer` was the only assertion that had to narrow, and it now allows exactly four named files |
| `test_bv_cite_safety_direct_renderer_bypassed` | Forged-token construction updated to the amended field list | The seal assertion is unchanged; the constructor signature grew |

Neither reconciliation weakens detection: any file outside the enumerated set
fails, and the forged token still raises `ValueError`.
