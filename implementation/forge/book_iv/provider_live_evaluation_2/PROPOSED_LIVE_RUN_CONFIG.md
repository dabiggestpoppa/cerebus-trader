# Proposed Live Run Config — BA-50 R2 section 9

## Two-stage live rerun

The next evaluation is incremental: Stage A qualification first, then Stage B
genuine evaluation only under separate operator authorization.

## Approved Nemotron configuration (baseline, config A)

| Parameter | Value |
|-----------|-------|
| Model | `nvidia/nemotron-3.5-super-vl:free` |
| Downstream provider | NVIDIA (single approved route) |
| Endpoint | https://openrouter.ai/api/v1/chat/completions |
| Input / output price | $0 / $0 (verified free route) |
| Routing policy | `{"order": ["nvidia"], "allow_fallbacks": false}` |
| Approved providers | `["nvidia"]` |
| Structured output | Enabled (`response_format: {type: json_schema, strict: true}`) |
| Reasoning effort | `low` (`{"reasoning": {"effort": "low"}}`) |
| Max completion tokens | 2,048 (config A) / 8,192 (config B proposal) |
| Prompt token bound | 8,192 (serialized bytes) |
| Request timeout | 120 seconds |
| Max total outbound attempts | 10 (not reset) |
| Attempts per case | 1 |
| Automatic retries | Disabled |
| Paid fallback | Prohibited |
| Max budget | $5.00 |
| Max attempt cost | $0.00 |
| Pricing revision | `PRICING_REVISION_ZERO_OBSERVED_V1` |
| Tokenizer revision | `TOKENIZER_REVISION_UNSPECIFIED_V1` |
| Privacy approved | Per operator decision (see PRIVACY_ROUTE_VERIFICATION.md) |
| Evaluation authorized | Per operator decision |
| Real execution approval | `FORGE_OPENROUTER_FORCE_CONTROLLED_LIVE=1` |

## Stage A — qualification

**One live canonical-definition request** using the approved Nemotron
configuration (config A: reasoning effort low, 2,048 completion tokens).

Requirements:
- Verified zero-price route
- Valid structured completion
- Known zero billing
- Full attempt telemetry (AttemptTelemetry contract)
- Current IV.5 validation
- Verified Book V presentation

If unsuccessful: preserve the result and diagnose the exact failure stage.
No automatic retry. No paid model substitution.

## Stage B — genuine evaluation

Only proceeds under **separate operator authorization** and the approved
attempt envelope.

Executes the remaining genuine R4 questions (GEN-03 through GEN-06, plus
re-execution of GEN-01 and GEN-02 if the operator elects) using the same
approved configuration.

Rules:
- Do not alter the frozen expected outcomes after execution.
- Do not automatically retry failed cases.
- Do not substitute a paid model.

## Configuration B (expanded completion budget) — proposal only

| Parameter | Value |
|-----------|-------|
| Reasoning effort | low |
| Max completion tokens | 8,192 |

**The 8,192 completion limit is a proposal, not a newly authorized live setting.**
It requires separate operator authorization before use. Rationale: Nemotron
consumes ~94.8% of completion tokens on reasoning (1,011 of 1,066 in the
probe), so a higher budget may be needed for governed JSON responses.

## Configuration C (reasoning suppression / explicit budget) — conditional

Only if the actual NVIDIA endpoint supports it. The exact request parameter
for disabling reasoning or setting a reasoning token budget is not verified
from official documentation. Requires offline request-construction tests and
operator approval before any live use.

## Environment variables for live execution

```
FORGE_OPENROUTER_ENABLED=true
FORGE_OPENROUTER_MODEL=nvidia/nemotron-3.5-super-vl:free
FORGE_OPENROUTER_API_ENDPOINT=https://openrouter.ai/api/v1/chat/completions
FORGE_OPENROUTER_TIMEOUT_SECONDS=120
FORGE_OPENROUTER_MAX_COMPLETION_TOKENS=2048
FORGE_OPENROUTER_STRUCTURED_OUTPUT=true
FORGE_OPENROUTER_PRICING_REVISION=PRICING_REVISION_ZERO_OBSERVED_V1
FORGE_OPENROUTER_TOKENIZER_REVISION=TOKENIZER_REVISION_UNSPECIFIED_V1
FORGE_OPENROUTER_PRIVACY_APPROVED=<operator decision>
FORGE_OPENROUTER_EVALUATION_AUTHORIZED=<operator decision>
FORGE_OPENROUTER_ROUTING_POLICY={"order":["nvidia"],"allow_fallbacks":false}
FORGE_OPENROUTER_APPROVED_RETURNED_MODELS=nvidia/nemotron-3.5-super-vl:free
FORGE_OPENROUTER_MAX_ATTEMPT_COST_USD=0
FORGE_OPENROUTER_REASONING_EFFORT=low
FORGE_OPENROUTER_FORCE_CONTROLLED_LIVE=1
```

The `FORGE_OPENROUTER_API_KEY` is supplied through the attached secret file,
read from the environment at execution time, never printed, never committed,
redacted as `REDACTED` in every receipt.
