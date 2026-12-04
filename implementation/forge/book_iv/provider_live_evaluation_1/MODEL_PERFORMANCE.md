# BA-50 model performance — actual measurements

## From `RECEIPT_LIVE_V1.json` (controlled evaluation, live)

| Metric | Value |
|---|---|
| Transport | real HTTPS (no MockTransport) |
| Total duration | 30.75 seconds |
| Outbound attempts | 2 |
| Transport successes | 2 (HTTP 200, provider reachable, routing to Nvidia honored) |
| Transport failures | 0 |
| Structured-output accepted at gateway | 1 of 2 attempts (GEN-01 produced a consumable draft; GEN-02's response was malformed) |
| Provider-reported cost | $0.00000000 (zero-price route) |
| Committed exposure | $0.00000000 |
| Per-attempt latency | Not instrumented in the receipt schema; total duration 30.75s across 2 attempts |
| Token consumption | Not recorded in the receipt schema; see probe observations below |

## From BA-50 section 2 capability probes (not evaluation cases)

| Probe | Prompt tokens | Completion tokens | Reasoning tokens | Cost | Finish reason |
|---|---|---|---|---|---|
| Simple text ("ping") | 21 | 16 | 16 | 0 | length (content null) |
| Simple text + reasoning low | 21 | 60 | 56 | 0 | stop (content "pong") |
| Draft JSON + reasoning low + max 2048 | 77 | 1,066 | 1,011 | 0 | stop (consumable draft JSON) |

Observed behavior: this reasoning model consumes completion budget on reasoning
before emitting visible content; `reasoning_effort: low` is required for the
governed structured-output path to produce consumable content within the
authorized 2,048-token completion limit. With default reasoning, content was
null within 512 tokens and the call errored at 2,048 tokens.

No per-attempt latency or token breakdown is available from the receipt; these
are probe observations, not evaluation measurements.

## Comparison with R4 offline results

Offline results are scripted (MockTransport) and not comparable to live model
performance; they are reported separately in `r4/` and not combined here
(BA-50 section 10).
