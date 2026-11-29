# ACCEPTANCE — EV-GATE-02 — Final Citation Assurance & Scope Reconciliation

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Gate:** `EV-GATE-02` — IV.5 public citation presentation contract (R26 of IV.5)
**Owner:** Product/UX
**Directive:** GLX FORGE — BUILD AGENT #46, Phase 7 — bounded acceptance inventory, measured evidence, no skips/xfails/assertion-free drivers.

## 1. Binding requirements of EV-GATE-02 (exactly two)

| # | Requirement | Source | Status | Evidence |
|---|-------------|--------|--------|----------|
| 1 | Ratified citation-surface specification (F3 product-owner decision) | IV.5 FEASIBILITY_GATE.md R26; IV.6 FEASIBILITY_GATE.md §4.1 `EV-GATE-02` | Satisfied | `citation_gate_1/BOOK_V_CITATION_SURFACE_CONTRACT_V1.md` (OPTION B ratified); `citation_gate_1/PRODUCT_OWNER_RATIFICATION_V1.md` |
| 2 | IV.6 citation metrics re-baselined against that specification | IV.6 FEASIBILITY_GATE.md §4.1 `EV-GATE-02` | Satisfied | `citation_gate_1/CITATION_METRIC_BASELINE_V1.md`; `app/forge/ask_cerebus/evaluation/citation_surface.py` (six additive `citation_surface_*_v1` metrics; V1 frozen) |

Both binding requirements are satisfied. The gate awaits **product-owner confirmation** of this closure evidence (the gate is not self-closed; see CLOSURE_DECISION.md).

## 2. Acceptance inventory (18 items)

Each item states the requirement, the verification performed, and the measured result. No skips, xfails, or assertion-free drivers.

| # | Requirement | Verification | Measured result |
|---|-------------|--------------|-----------------|
| 1 | **Canonical evidence identity** — a `sha256:` nested reference is the identifier binding of its own source | `ReferenceSurface.authorizes_nested()` / `_nested_withheld_reason()`; own digest authorized, cross-identity digest refused | `authorizes_nested(sha256(source), citation_source_ref_id=source)` → `True`; `authorizes_nested(sha256(other), ...)` → `False` |
| 2 | **Alias-only membership rejection** — resolvability (`PackageIndex.resolve()`) never grants independent evidence authority | `_claims_citing()` associates support only for claims that declared the source and the validator set accepted | `NEG.XAU.GAME.001` (package member, cited by another claim) never becomes support for `CL.XAU.GAME.001` (`test_ba45_same_package_unrelated_evidence_is_not_support`) |
| 3 | **Ambiguous reference rejection** — duplicate/ambiguous aliases grant no disclosure authority | `_filter_nested()` dedupes; non-own digests are `WITHHELD_UNPROVEN` | Alias citation record: `provenance_refs == ()`, `withheld_count == 1`, `provenance_status == INCOMPLETE` |
| 4 | **Same-package unrelated evidence** — same package ≠ same claim | `_claims_citing()` matches `citation_ref_id in declared` or resolved-source equality per claim | Same-package item cited by a different claim excluded from this claim's support |
| 5 | **Consumer exposure restrictions** — internal/protected tokens never render | `is_internal_ref()` superset (IV.5) + `_INTERNAL_TOKENS`/`_PROTECTED_TOKENS` (Book V); `classify_reference()` internal checks run first | `claim_id`, `evidence_id`, `object_id`, `item_id`, `row_id`, `PKG.*`, `MFD.*`, `CTX.*`, `ROW.*`, `ITEM.*`, UUIDs, paths, SQL, traceback → `INTERNAL_OR_PROTECTED`; never in rendered HTML |
| 6 | **Valid claim-to-evidence association** — `supported_claim_ids` is validator-attested, not entailment | `_claims_citing()` requires claim declared source + full validator set accepted; contract states support ≠ natural-language entailment | `supported_claim_ids` populated only for validated claims; documented non-entailment |
| 7 | **Cross-generation isolation** — wrong-generation reference never promoted | `_nested_withheld_reason()` `WITHHELD_CROSS_GENERATION`; `authorize_citation` `generation_not_authorized` / `authority_generation_mismatch` | Wrong-generation citation refused; correct generation still authorized (`test_bv_auth_wrong_generation_reference_rejected`) |
| 8 | **Cross-response isolation** — authority bound to one `answer_id` | `answer_reference_surface()` filters sidecar records by `answer_id`; `_authorization()` refuses transplanted authorizations | Foreign-answer records ignored; citation rendered `citation-unavailable` in another answer (`test_bv_auth_per_answer_authorization`, `test_bv_auth_q5_global_membership_cross_response_defect`) |
| 9 | **Current authority removal** — current contract + absent sidecar = fail closed | `authorize_citation()` refuses `no_upstream_authority` when `authority_contract == CITATION_AUTHORITY_CONTRACT_V1` and no record covers the citation | Sidecar removed → nothing projected; no completeness claim rendered (`test_ba47_current_authority_removed_fails_closed`) |
| 10 | **Empty-sidecar downgrade** — genuine legacy keeps V2, no completeness claim | Empty `citation_authority_contract == ""` selects BA-44 V2 derivation; `provenance_status == ""` | Explicit legacy ingestion → `authorized_for_response_legacy`, no completeness claim (`test_ba47_genuine_legacy_keeps_v2_derivation`) |
| 11 | **Invalid-sidecar downgrade** — mismatched type/status/generation/contract refused, never repaired | `authorize_citation()` field-agreement checks: `authority_type_mismatch`, `authority_status_mismatch`, `authority_generation_mismatch`, `unsupported_authority_contract`, `unknown_provenance_state` | Each mismatch refused by reason; no fallback to legacy |
| 12 | **Explicit legacy compatibility** — legacy DTO honored only when contract is explicitly empty | Legacy path selected only by empty contract, never by disappearing authority | `citation_authority_contract == ""` → legacy V2; current contract + missing record → fail closed |
| 13 | **Truthful completeness** — COMPLETE/INCOMPLETE/UNAVAILABLE pinned to declared material | `build_citation_authority` status logic; withheld elements counted but identities never disclosed | Zero declared → `UNAVAILABLE`; any withheld → `INCOMPLETE`; all verified → `COMPLETE` (`test_ba46_provenance_completeness_*`) |
| 14 | **Original V1 payload preservation** — `citation_authority` sidecar not serialized; `answer_id` unchanged | `ValidatedAnswer.payload()` key set unchanged; `citation_authority_contract` not in payload | Byte-identical V1 payload; frozen Q5 record hashes reproduce |
| 15 | **Frozen answer identities** — 46/46 Q5 `answer_id` values reproduce | Historical Q5 records unchanged | 46/46 identities reproduce (`RATIFICATION_SUPPLEMENT.md` §2) |
| 16 | **Original refusal behavior** — six codes, F-07a Option C unchanged; refusals never render as answers | `REFUSAL_CODES`, `REFUSAL_PRECEDENCE`, `refusal_for()` ordering; six refusal-code tests | All six codes render as refusals, never answers (`test_bv_auth_six_refusal_codes_preserved`) |
| 17 | **Evaluation V4 reproducibility** — V4 harness reproduces committed measurement exactly | `measure_evaluation_v4.py` vs `EVALUATION_V4_MEASUREMENT.json` | Byte-identical: 25 declared / 24 observed cases, ground-truth digest match, all 10 metrics identical (see EVALUATION_RECEIPT.md) |
| 18 | **Frozen-source integrity** — Book I–III and unrelated IV.5 byte-identical vs BA-44 baseline; only authorized files differ | `test_bv_auth_frozen_upstream_integrity` tree-ids + baseline diff | Green at final HEAD (2979 passed / 0 failed / 29 skipped); guard amended to recognize BA-48's additive `provider_integration_1/` evidence dir and `app/forge/adapters/` OpenRouter code (narrow hash-pin amendment, no answer-behavior change) |

## 3. Non-acceptance conditions (not met — gate not closed without owner confirmation)

Citation-surface acceptance is **not** granted if any of the following holds:

1. Product-owner confirmation of closure evidence has not been recorded (EV-GATE-02 is F3; owner decision required).
2. BV-F2-02 (citation renderer) or BV-F3-01 (citation-surface spec) is implemented/admitted before EV-GATE-02 closes with evidence.
3. The citation surface exposes any INTERNAL-ONLY field (`object_id`, `claim_id`, `evidence_id`, `result_value`, `text`, `score`, `exposure`, `trust_class`, `item_id`, `text_sha256`).
4. The citation surface invents provenance, substitutes evidence, changes generation, promotes historical to current, or bypasses IV.5 validation.
5. `is_internal_ref()` or `CITATION_OUTSIDE_PACKAGE` enforcement is weakened.
6. Book IV regression baseline regresses (must remain 0 failed).

## 4. Regression result at final HEAD

| Scope | Result |
|-------|--------|
| Full repository regression | 2,979 passed / 0 failed / 29 skipped |
| Citation suites (Book IV assurance + Book V presentation/runtime/UI/golden/adversarial) | All pass |
| Evaluation V4 reproduction | Byte-identical to committed `EVALUATION_V4_MEASUREMENT.json` |
| Frozen-source integrity guard | Green |
| IV.2 / IV.3 source | Unmodified |
| Q5 / EV-001–EV-178 fixtures | Unmodified |

BG-A: PASS · BG-B: PASS · BG-C: BLOCKED (independently of EV-GATE-02; pending IV.2/IV.3 content-digest contract decision and other F4 production gates).
