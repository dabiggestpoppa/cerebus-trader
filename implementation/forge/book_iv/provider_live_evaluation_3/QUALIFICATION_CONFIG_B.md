# BA-50 R3 — Nemotron Qualification Preparation (configuration B)

Status: **PREPARED, NOT EXECUTED.** No live request was transmitted while
producing this document. Live execution remains pending explicit operator
authorization for the revised privacy and attempt envelope.

## 1. Proposed configuration B

| Parameter | Value |
|-----------|-------|
| Model | `nvidia/nemotron-3.5-super-vl:free` |
| Completion limit | `8192` tokens (`FORGE_OPENROUTER_MAX_COMPLETION_TOKENS=8192`) |
| Reasoning effort | `low` (`FORGE_OPENROUTER_REASONING_EFFORT=low`) |
| Request timeout | `180` seconds (`FORGE_OPENROUTER_TIMEOUT_SECONDS=180`) |
| Downstream provider | NVIDIA only (`FORGE_OPENROUTER_APPROVED_PROVIDERS=nvidia`) |
| Routing policy | `{"order": ["nvidia"], "allow_fallbacks": false}` |
| Endpoint | `https://openrouter.ai/api/v1/chat/completions` |
| Input / output price | `$0 / $0` (verified zero-price route) |
| Pricing revision | `PRICING_REVISION_ZERO_OBSERVED_V1` |
| Tokenizer revision | `TOKENIZER_REVISION_UNSPECIFIED_V1` |
| Max attempt cost | `$0.00` (`FORGE_OPENROUTER_MAX_ATTEMPT_COST_USD=0`) |
| Max budget (envelope ceiling, never spendable on a zero-price route) | `$0.01` |
| Max outbound attempts | `1` (single case, not reset) |
| Attempts per case | `1` |
| Automatic retries | Disabled (one attempt per case; no retry loop) |
| Paid fallback | Prohibited (`allow_fallbacks: false`, single approved provider) |
| Context | Synthetic evaluation corpus only |
| Real execution approval | `FORGE_OPENROUTER_FORCE_CONTROLLED_LIVE=1` (operator) |

Zero expenditure is enforced in three independent places, not by the `$0.00`
label alone:

1. the pricing-derived reserve is exactly `0` and `max_attempt_cost_usd` is
   `0`, so no positive amount can be reserved;
2. `SpendingLedger.settle_success` halts on **any** positive provider-reported
   charge on a zero-cost route, compared against the **raw** reported cost
   before 8-decimal rounding (a charge below the previous rounding/tolerance
   floor still halts);
3. a halted ledger prevents publication: the adapter returns an empty,
   structure-less completion and the gateway routes it to a governed refusal,
   so no answer text can leave the process after a prohibited charge.

## 2. Single-case CLI selector

The qualification is bounded to one case through the existing harness:

```bash
python scripts/forge_openrouter_preflight.py \
  --mode controlled-live \
  --case GEN-01 \
  --receipt implementation/forge/book_iv/provider_live_evaluation_3/RECEIPT_QUALIFICATION_B.json
```

`--case` selects exactly one genuine case from the frozen dataset and fails
closed on an unknown id (the error lists the available ids and no receipt is
written). The selector does not alter the case, its expected outcome, the
dataset digest of the selected case, or the attempt envelope; it only narrows
the population. `--mode offline --case <ID>` exercises the same selector and
the same runner against `httpx.MockTransport` with no credential and no
network, and skips the adversarial response-injection suite so a one-case
receipt is never mixed with another suite.

## 3. NVIDIA free endpoint logging policy

The `:free` NVIDIA route on OpenRouter is not a privacy-preserving endpoint.
Its published terms allow the provider to log prompts and completions and to
use them for service operation and, depending on the provider's current
settings, for model improvement. Accordingly:

- **Only synthetic, non-proprietary evaluation context may be transmitted.**
  The frozen genuine evaluation corpus is synthetic by construction.
- **No proprietary CEREBUS material may be sent:** no book text, no model
  specifications, no setup cards, no curated corpus passages, no research
  findings.
- **No personal data may be sent:** no names, emails, account identifiers,
  session tokens, IP-bearing metadata, or user-authored queries.
- **No protected research may be sent:** no licensed market data, no
  third-party datasets, no pre-publication analysis.
- Receipts contain no prompts, credentials, provider bodies or reasoning
  traces; only redacted attempt telemetry (identity, counts, statuses,
  costs, timings) is retained.

The operator decision to accept this logging exposure for a synthetic-only
qualification run is recorded separately (`PRIVACY_ROUTE_VERIFICATION.md` in
`provider_live_evaluation_2/`). That acceptance does not extend to any other
corpus.

## 4. What this preparation does and does not prove

Proved offline:

- configuration B parses from the environment and satisfies every
  live-activation, pricing and spending requirement;
- the derived reserve is `$0.00` and the route admits no paid fallback;
- the single-case selector returns exactly the requested case and refuses
  unknown ids;
- the zero-expenditure prohibition halts on a sub-tolerance positive charge
  under configuration B and publishes no answer;
- the CLI writes the receipt through the real runner composition.

Not proved, and not claimed:

- that the NVIDIA endpoint returns a conforming structured completion at
  8,192 completion tokens with reasoning effort `low`;
- that the attempt completes within 180 seconds;
- any provider quality, recall or semantic capability.
