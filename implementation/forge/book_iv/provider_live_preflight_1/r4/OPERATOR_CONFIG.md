# BA-49 R4 — exact operator configuration and commands

No inference request is made by `preflight`. `controlled-live` is the only
command that can make a real provider request, and only with the complete
configuration below plus `FORGE_OPENROUTER_FORCE_CONTROLLED_LIVE=1`.

## Environment (Git Bash)

```bash
export FORGE_OPENROUTER_ENABLED=true
export FORGE_OPENROUTER_API_KEY='<operator secret; never committed or logged>'
export FORGE_OPENROUTER_MODEL='<approved OpenRouter model id>'
export FORGE_OPENROUTER_TIMEOUT_SECONDS=20
export FORGE_OPENROUTER_MAX_COMPLETION_TOKENS=512
export FORGE_OPENROUTER_STRUCTURED_OUTPUT=true
export FORGE_OPENROUTER_PRICING_REVISION='<approved pricing revision>'
export FORGE_OPENROUTER_TOKENIZER_REVISION='<approved tokenizer revision>'
export FORGE_OPENROUTER_PRIVACY_APPROVED=true
export FORGE_OPENROUTER_EVALUATION_AUTHORIZED=true
export FORGE_OPENROUTER_ROUTING_POLICY='{"order": ["<approved provider>"], "allow_fallbacks": false}'
export FORGE_OPENROUTER_INPUT_USD_PER_1K='<approved input price per 1K tokens>'
export FORGE_OPENROUTER_OUTPUT_USD_PER_1K='<approved output price per 1K tokens>'
export FORGE_OPENROUTER_MAX_ATTEMPT_COST_USD='<>= derived reserve>'
export FORGE_OPENROUTER_MAX_BUDGET_USD=5
export FORGE_OPENROUTER_MAX_OUTBOUND_ATTEMPTS=10
export FORGE_OPENROUTER_FORCE_CONTROLLED_LIVE=1
```

Requirements enforced by the code:

* `FORGE_OPENROUTER_PRICING_REVISION` must equal the pricing record
  revision derived from the price variables.
* Exactly one approved downstream provider must appear in
  `FORGE_OPENROUTER_ROUTING_POLICY.order`, and the pricing record is
  bound to it (R4.3).
* `FORGE_OPENROUTER_ROUTING_POLICY` must contain
  `"allow_fallbacks": false`; fallback is prohibited.
* The model must be the approved model id and the response must identify
  that same approved provider.
* `FORGE_OPENROUTER_MAX_ATTEMPT_COST_USD` must be at least the
  pricing-derived reserve. With the offline synthetic prices ($0.001/1K
  input, $0.02/1K output), a 512 completion-token limit and the
  validated 8,192-token prompt bound, the reserve is `$0.018432`.
  Recompute it if the completion-token limit or the prices change;
  a lower value is rejected before transport.
* Real execution requires the approved spending ledger, which the CLI builds
  from `FORGE_OPENROUTER_MAX_BUDGET_USD` and
  `FORGE_OPENROUTER_MAX_OUTBOUND_ATTEMPTS`.
* `FORGE_OPENROUTER_FORCE_CONTROLLED_LIVE=1` is explicit operator
  approval; without it `controlled-live` exits 1 and makes no request.

## Commands

Preflight (no inference request; exit 0 when every requirement is met):

```bash
python scripts/forge_openrouter_preflight.py --mode preflight
```

Offline evaluation (isolated `httpx.MockTransport`, no network, no charge):

```bash
python scripts/forge_openrouter_preflight.py --mode offline \
  --receipt implementation/forge/book_iv/provider_live_preflight_1/r4/RECEIPT_OFFLINE_R4.json
```

Operator-authorized controlled-live execution:

```bash
python scripts/forge_openrouter_preflight.py --mode controlled-live \
  --receipt implementation/forge/book_iv/provider_live_preflight_1/r4/RECEIPT_CONTROLLED_LIVE_R4.json
```

Acceptance proof of the same CLI composition with an isolated mock
transport (no outbound network; used by R4.A):

```bash
python scripts/forge_openrouter_preflight.py --mode controlled-live \
  --receipt /tmp/CONTROLLED_LIVE_R4.json \
  --transport-module scripts/forge_r4_mock_transport.py
```

## Exit codes

* `0`: preflight satisfied; or the evaluation executed every required case
  and the receipt passed acceptance (nonempty, exact, complete,
  presentation-verified, not halted, every case matched).
* `1`: preflight requirements unmet, operator approval missing, pricing
  invalid or not binding, serialized request exposure above the validated
  bound, reserve below the derived reserve, ledger halt (including
  unresolved billing), or any evaluation mismatch/incompleteness.

## Remaining operator decisions

* The approved model id and the single approved downstream provider.
* The approved revision strings (pricing and tokenizer).
* The approved per-1K input/output prices and the resulting per-attempt
  reserve and total budget.
* Whether to execute the separately authorized first inference
  (`controlled-live` with the real transport).
