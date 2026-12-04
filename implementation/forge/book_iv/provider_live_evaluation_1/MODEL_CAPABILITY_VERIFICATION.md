# BA-50 model capability verification — nvidia/nemotron-3.5-super-vl:free

Source of observations: direct calls to the OpenRouter chat completions endpoint
during BA-50 section 2 verification (before the controlled evaluation). These
were capability probes, not evaluation cases; they are not part of the
10-attempt evaluation envelope and are not in `RECEIPT_LIVE_V1.json`.

## Verified

| Item | Observed value |
|---|---|
| API platform | OpenRouter |
| Endpoint | https://openrouter.ai/api/v1/chat/completions (allowlisted by the adapter) |
| Model returned in responses | `nvidia/nemotron-3.5-super-vl:free` (exact match to the configured model) |
| Downstream provider returned | `Nvidia` (case differs from the routing slug `nvidia`; matched case-insensitively) |
| Pricing (per 1K input / output) | $0 / $0 — `usage.cost` was 0 in every probe response; model is listed as free |
| Structured output | `response_format: {type: json_schema, strict: true}` accepted with HTTP 200 |
| Reasoning behaviour | The model emits reasoning tokens and no visible content under default reasoning (content null, finish `length`/`error` within the tested limits). With `"reasoning": {"effort": "low"}` it emits visible content and `finish_reason: stop` within 2,048 completion tokens. |
| Observed completion usage (probe, similar prompt) | prompt 77, completion 1,066 (1,011 reasoning), cost 0 |
| Rate limits, retention, training | Not separately verified beyond the calls made |

## Compatibility correction applied

`FORGE_OPENROUTER_REASONING_EFFORT=low` is passed through as
`{"reasoning": {"effort": "low"}}` in the request body. This is opt-in per
environment, verified necessary against this model, and changes request shape
only — no pricing, routing, spending, or safeguard relaxation (see section 11
of the BA-50 directive and `FREE_MODEL_ACCOUNTING.md`).

## Not verified

Endpoint-level rate limits, privacy/retention terms beyond the routing policy
restrictions, and behaviour above 2,048 completion tokens (not tested; the
authorized completion limit is 2,048).
