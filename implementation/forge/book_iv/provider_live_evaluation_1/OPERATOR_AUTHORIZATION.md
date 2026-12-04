# BA-50 operator authorization envelope

Redacted: no credential or protected material is recorded here. The operator
credential (`FORGE_OPENROUTER_API_KEY`) was supplied locally through the
attached secret file, read from the environment at execution time, never
printed, never committed, and redacted as `REDACTED` in every receipt.

## Approved execution envelope

| Parameter | Value |
|---|---|
| API platform | OpenRouter |
| Model | `nvidia/nemotron-3.5-super-vl:free` |
| Downstream provider | NVIDIA (single approved route) |
| Input / output price | $0 / $0 (verified free route) |
| Authorized paid expenditure | $0 |
| Initial completion limit | 2,048 tokens |
| Prompt exposure bound | 8,192 tokens (validated, serialized bytes incl. schema and headers) |
| Request timeout | 120 seconds |
| Genuine evaluation questions | 6 (frozen R4 genuine dataset) |
| Maximum total outbound inference attempts | 10 |
| Attempts per case | 1 |
| Automatic retries | Disabled (adapter never retries) |
| Provider fallback | Disabled (`allow_fallbacks: false`) |
| Paid fallback | Prohibited |
| Structured output | Enabled |
| Reasoning effort | `low` (BA-50 compatibility correction, opt-in) |
| Real execution approval | `FORGE_OPENROUTER_FORCE_CONTROLLED_LIVE=1` |

## Pricing record (bound)

| Field | Value |
|---|---|
| Revision | `PRICING_REVISION_ZERO_OBSERVED_V1` |
| Model | `nvidia/nemotron-3.5-super-vl:free` |
| Provider | `nvidia` |
| Input USD per 1K | 0 |
| Output USD per 1K | 0 |
| Derived per-attempt reserve | $0.00000000 |

## Tokenizer revision

`TOKENIZER_REVISION_UNSPECIFIED_V1` — the conservative exposure bound is
byte-based (`serialized_prompt_bound`), so it does not depend on a specific
tokenizer; no tokenizer revision was verified for this route.

## Preflight

`python scripts/forge_openrouter_preflight.py --mode preflight` — exit 0,
every live-activation, pricing, and spending requirement satisfied, no
inference request made (see `PREFLIGHT_RECEIPT.json`).

## Live execution

`python scripts/forge_openrouter_preflight.py --mode controlled-live
--receipt implementation/forge/book_iv/provider_live_evaluation_1/RECEIPT_LIVE_V1.json`
— real HTTPS transport, no `--transport-module`, operator approval set.
See `RECEIPT_LIVE_V1.json`, `CASE_RESULTS.md`, and `GATE_DECISION.md`.
