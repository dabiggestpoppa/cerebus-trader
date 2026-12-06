# BA-50 R2 Acceptance Criteria

## Code corrections

| Requirement | Status |
|-------------|--------|
| Accounting independence: billing established before content validation | PASS — `_parse_response()` reordered in `openrouter.py` |
| Null content + valid billing: billing settled, completion refused | PASS — tested |
| Truncated content + valid billing: billing settled, completion refused | PASS — tested |
| Invalid JSON content + valid billing: billing settled, draft refused | PASS — tested |
| Missing billing: unknown billing, ledger halts | PASS — existing tests preserved |
| Nonzero cost on free route: ledger halts, never rounded to zero | PASS — tested |
| Frozen `LLMProvider` interface unchanged | PASS |
| IV.4 accounting contract not weakened | PASS |

## Attempt telemetry

| Requirement | Status |
|-------------|--------|
| `AttemptTelemetry` dataclass with all 17 fields | PASS |
| `last_attempt_telemetry` populated on every generate() call | PASS |
| Telemetry captures case_id, attempt_id, http_status, provider/model identity, tokens, cost, latency, rejection stage, failure reason | PASS |
| No raw prompts, credentials, reasoning traces, or provider bodies retained | PASS |

## Tests

| Suite | Result |
|-------|--------|
| All existing OpenRouter adapter tests (test_forge_openrouter_adapter.py) | 51 passed |
| All R2 acceptance drivers (test_forge_openrouter_r2.py) | 47 passed |
| New accounting-independence tests | 5 added, all passing |
| New telemetry assertions | Added to existing tests |
| Full repository regression (excluding pre-existing frozen-integrity failure) | 3052 passed / 29 skipped |

## Pre-existing condition

`test_forge_book_v_runtime_citation_authority.py::test_bv_auth_frozen_upstream_integrity`
fails because `implementation/forge/book_iv/provider_live_evaluation_1/`
(BA-50 evidence, committed at ceb74f9) is not excluded from the frozen-upstream
diff check. This failure predates BA-50 R2 and is unrelated to the code
corrections in this directive.

## Gate

**EV-GATE-01 remains OPEN.** The original BA-50 controlled evaluation did not
pass acceptance (0/6 matched, ledger halted). BA-50 R2 corrects the
demonstrated accounting-independence defect and prepares a narrowly bounded
Nemotron rerun, but does not execute any live inference. A fresh operator
authorization is required before Stage A qualification.
