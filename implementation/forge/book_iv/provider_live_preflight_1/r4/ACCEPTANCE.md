# BA-49 R4 acceptance matrix

| # | Requirement | Implementation | Control |
| --- | --- | --- | --- |
| 1 | CLI constructs the approved ledger before execution; adapter still refuses real transport without one | `run_controlled_live()` builds `SpendingLedger` from `_budget_envelope()`; `OpenRouterAdapter.generate()` refuses `real execution requires a spending ledger` | `R4.A`; `R3.3` (adapter + harness refusal) |
| 2 | Six distinct genuine questions; fabricated citations, malformed drafts, generation substitutions and dropped restrictions moved to adversarial controls | `evaluation.py`: `_package(question, intent, ...)`, `genuine_cases()`, `adversarial_cases()` | `R4.B`; `R3.7`, `R3.8` |
| 3 | Actual serialized exposure measured including schema and headers; structured-output schema and overhead bounded | `serialized_prompt_bound()`, `PROMPT_TOKEN_BOUND = 8192`, adapter pre-transport rejection | `R4.C`; `PRICING_BOUND_R4.json` |
| 3 | Request exceeding its reserved exposure rejected before transport | adapter compares `max_attempt_cost_usd` with `pricing.reserve_usd(exposure, completion)` | `R4.C` |
| 3 | Pricing bound to revision, approved model and downstream provider; invalid config rejected, not defaulted | `AttemptPricing.binds()`, `OpenRouterConfig.__post_init__`, `validated_reserve()` | `R4.C`; `R3.5` |
| 4 | Receipt requires nonempty expected population, exact identity, no duplicates/missing, every required presentation verified, no unresolved halt | `EvaluationReceipt.all_matched`, `coverage`, `presentation_verified` | `R4.D`; `R3.10`, `R3.11` |
| 4 | Cases not transmitted because of a halt recorded separately | `run_evaluation()` halt break; `coverage.not_transmitted_case_ids` | `R4.D` |
| 4 | Reserved exposure never presented as billed cost | payload `total_exposure_usd` + `total_reported_provider_cost_usd`, `cost_basis` | `R4.A`, `R4.F` |
| 4 | Implementation identity, dataset digest and redacted approval envelope pinned | `IMPLEMENTATION_IDENTITY`, `dataset_digest()`, `approval_envelope()` | `R4.A` |
| 5 | Real execution requires explicitly approved downstream route; actual provider identity verified | `_parse_response()` requires approved provider identity; missing identity refused | `R4.E` |
| 5 | Fallback prohibited | `routing_policy.allow_fallbacks is False` activation gate; forced `False` in request | `R3.6` |
| 5 | Unresolved billing after an attempt halts subsequent attempts | `generate()` except-path halt on missing/invalid billing | `R4.F`; `R3.1` |
| 5 | Known charges preserved even if IV.5 refuses | settlement in adapter before validation; `reported_cost_usd` preserved | `R4.F` |
| 6 | Focused regression controls A–F, no skips/xfails | `tests/test_forge_openrouter_r4.py` | 6 passed |
| 6 | Existing provider suites, historical evaluation reproducibility, frozen guards, full regression | provider suites + guard + full suite | 144 passed; full regression in `FULL_REGRESSION_R4.txt` |

No skips, xfails or assertion-free controls were added.
