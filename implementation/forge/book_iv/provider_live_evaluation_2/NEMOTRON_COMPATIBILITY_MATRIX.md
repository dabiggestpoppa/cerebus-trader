# Nemotron Compatibility Matrix — BA-50 R2 section 6

## Selected model

`nvidia/nemotron-3.5-super-vl:free` via OpenRouter, downstream provider NVIDIA,
single route, `allow_fallbacks: false`.

## Verified model facts (from BA-50 section 2 capability probes)

| Item | Observed value |
|------|----------------|
| API platform | OpenRouter |
| Endpoint | https://openrouter.ai/api/v1/chat/completions |
| Model returned | `nvidia/nemotron-3.5-super-vl:free` (exact match) |
| Downstream provider returned | `Nvidia` (case-insensitive match to routing slug `nvidia`) |
| Pricing | $0 / $0 per 1K input/output |
| Structured output | `response_format: {type: json_schema, strict: true}` accepted (HTTP 200) |
| Reasoning (default) | Content null, finish `length`/`error` within limits — no visible content |
| Reasoning (effort: low) | Visible content, `finish_reason: stop` within 2,048 completion tokens |
| Probe usage (draft JSON + reasoning low) | prompt 77, completion 1,066 (1,011 reasoning), cost 0 |
| Reasoning share of completion | ~94.8% (1,011 / 1,066 tokens) |

## Documentation sources consulted

### OpenRouter model page: `nvidia/nemotron-3.5-super-vl:free`

URL: `https://openrouter.ai/nvidia/nemotron-3.5-super-vl:free` (accessed 2026-12-06)

Key extracts:
- "Reasoning is on by default and can be turned off or given a token budget."
- "Yes. The pricing shown on this page for Nemotron 3.5 Super VL (free) is zero, so you are not charged for prompt or completion tokens."
- "Nemotron 3.5 Super VL (free) has a 1,000,000 token context window. It supports up to 131,072 completion tokens."
- "Yes. Nemotron 3.5 Super VL (free) accepts tools and tool_choice for function calling. It also supports structured outputs via a JSON schema in response_format."
- "Nemotron 3.5 Super VL (free) is served by 1 provider on OpenRouter: NVIDIA."
- "Not currently available through EU in-region routing."

### Privacy statement (from model page)

"For the free endpoint, please do not upload any confidential information or personal data (such as voices or faces of people). Your use is logged for security purposes and to improve NVIDIA products and services. The logged session data for improvement purposes is not linked to your identity or any persistent identifier."

## Compatibility findings

| Question | Answer | Basis |
|----------|--------|-------|
| Reasoning controls available? | Yes | Model page: "Reasoning is on by default and can be turned off or given a token budget." Verified via probes: `reasoning.effort: low` produces consumable content |
| Can reasoning be disabled? | Yes (per model page) | "can be turned off" — but exact request parameter not verified from official docs |
| Reasoning-token budget supported? | Yes (per model page) | "or given a token budget" — exact parameter not verified from official docs |
| Reasoning effort honored by NVIDIA endpoint? | Yes | Verified live: `{"reasoning": {"effort": "low"}}` produced consumable structured output within 2,048 tokens |
| Strict JSON-schema support? | Yes | "structured outputs via a JSON schema in response_format" — verified via probes with `strict: true` |
| Maximum completion limit? | 131,072 tokens | Model page: "supports up to 131,072 completion tokens" |
| Visible + reasoning tokens share budget? | Unverified | Not documented on OpenRouter model page; probe showed 1,011/1,066 reasoning within 2,048 limit, but whether the full 131,072 applies to visible+reasoning combined or visible only is unknown |

## Hypotheses (unverified)

- **Reasoning suppression**: Passing `{"reasoning": {"effort": "low"}}` is confirmed working. Passing `{"reasoning": {"effort": "none"}}` or omitting the `reasoning` field entirely to disable reasoning is hypothesized but not verified against this endpoint.
- **Reasoning token budget**: The model page says a token budget is supported, but the exact OpenRouter request parameter (e.g. `{"reasoning": {"max_tokens": N}}`) is not documented in sources consulted.
- **Budget sharing**: Whether reasoning tokens and visible completion tokens share the 131,072 completion-token budget is unverified. The probe (1,011 reasoning + ~55 visible = 1,066 total within 2,048) is consistent with shared budgeting but does not prove it.

## Unmeasured conditions

- Endpoint rate limits for the free route
- NVIDIA endpoint data retention and training conditions beyond the routing-policy restriction
- Behavior above 2,048 completion tokens (not tested; authorized limit is 2,048)
- Whether `reasoning.effort` values other than "low" are honored
- Whether reasoning can be fully disabled via the OpenRouter chat completions endpoint

## Candidate configurations for operator consideration (section 9)

| Config | Reasoning effort | Max completion tokens | Status |
|--------|-----------------|----------------------|--------|
| A. Existing baseline | low | 2,048 | Verified working (GEN-01 produced consumable draft) |
| B. Expanded completion budget | low | 8,192 | Proposal only — not authorized as a live setting; 8,192 < 131,072 max |
| C. Reasoning suppression or explicit budget | TBD | TBD | Only if endpoint supports it — parameter not verified from official docs |

The 8,192 completion limit in config B is a proposal, not a newly authorized live
setting. Config C requires verification of the actual request parameter against
the NVIDIA endpoint before any live use.
