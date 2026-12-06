# Rerun Entry Decision — BA-50 R2 section 9

## Decision

**READY_FOR_OPERATOR_AUTHORIZED_NEMOTRON_RERUN** — conditional on the
operator decisions listed below.

No live inference has been executed or is authorized by this directive alone.
All code corrections are complete, all tests pass, and all evidence files are
published. The system is prepared for a two-stage live rerun.

## What was corrected

1. **Accounting independence** (`openrouter.py`): `_parse_response()` now
   establishes billing metadata (`_parse_usage()`) before validating completion
   content and structured draft. A malformed completion no longer invalidates
   otherwise valid billing evidence.
2. **Attempt telemetry** (`openrouter.py`): New `AttemptTelemetry` dataclass
   captures 17 redacted fields per attempt, populated on success and failure.
3. **Tests**: 5 new accounting-independence tests added; 2 existing tests
   updated to reflect the new refused-completion-with-billing behavior.

## What was NOT done (per STOP conditions)

- No additional real inference
- No paid requests
- No paid fallback
- No model substitution (still `nvidia/nemotron-3.5-super-vl:free`)
- No validator weakening (IV.5 unchanged)
- No citation redesign
- No production deployment

## Operator decisions required before Stage A

1. **Privacy configuration**: The NVIDIA free endpoint logs usage for security
   and improvement (not ZDR). No `data_collection: deny` parameter is
   available. The operator must decide whether to proceed given this
   incompatibility (see PRIVACY_ROUTE_VERIFICATION.md).

2. **Privacy approvals in config**: `FORGE_OPENROUTER_PRIVACY_APPROVED` and
   `FORGE_OPENROUTER_EVALUATION_AUTHORIZED` must be set to `true` in the live
   environment, or the adapter will fail closed.

3. **Completion token config**: Choose config A (2,048, verified) or approve
   config B (8,192, proposal only). Config C requires verification of the
   reasoning parameter against the endpoint.

4. **Fresh outbound-attempt authorization**: The exact total of prior outbound
   attempts (including capability probes) cannot be established (recorded as
   UNKNOWN). The original 10-attempt authorization has not been reset. The
   operator must confirm whether the remaining 8 attempts are available for
   the rerun or provide a new authorization.

## Stage A — qualification

Single live canonical-definition request (GEN-01: "What does rekeying mean?")
using config A (reasoning effort low, 2,048 completion tokens).

Success criteria:
- Verified zero-price route ($0/$0)
- Valid structured completion (HTTP 200, consumable JSON)
- Known zero billing (`usage.cost` == 0)
- Full attempt telemetry recorded
- Current IV.5 validation
- Verified Book V presentation

If Stage A fails: preserve the result, diagnose the exact failure stage, do
not retry automatically.

## Stage B — genuine evaluation

Only under separate operator authorization. Executes remaining genuine R4
questions (GEN-03 through GEN-06) using the same approved configuration.
Frozen expected outcomes are not altered after execution.

## Final verdict

`READY_FOR_OPERATOR_AUTHORIZED_NEMOTRON_RERUN`
