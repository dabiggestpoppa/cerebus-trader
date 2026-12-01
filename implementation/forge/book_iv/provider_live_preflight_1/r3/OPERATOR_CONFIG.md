# BA-49 R3 Operator Configuration

This is the exact configuration the harness reads. Values marked `<...>` are
operator-supplied and must never be committed. No credential is stored in this
repository.

## Environment

```bash
# Activation
export FORGE_OPENROUTER_ENABLED=true
export FORGE_OPENROUTER_API_KEY='<operator OpenRouter key, injected at run time>'
export FORGE_OPENROUTER_MODEL='<exact approved model id>'
export FORGE_OPENROUTER_API_ENDPOINT='https://openrouter.ai/api/v1/chat/completions'
export FORGE_OPENROUTER_PRIVACY_APPROVED=true
export FORGE_OPENROUTER_EVALUATION_AUTHORIZED=true

# Provenance
export FORGE_OPENROUTER_PRICING_REVISION='<approved pricing revision>'
export FORGE_OPENROUTER_TOKENIZER_REVISION='<approved tokenizer revision>'

# Bounds
export FORGE_OPENROUTER_MAX_COMPLETION_TOKENS=512
export FORGE_OPENROUTER_ROUTING_POLICY='{"order":["<approved-provider>"],"allow_fallbacks":false}'
export FORGE_OPENROUTER_INPUT_USD_PER_1K='<validated input price per 1K tokens>'
export FORGE_OPENROUTER_OUTPUT_USD_PER_1K='<validated output price per 1K tokens>'
export FORGE_OPENROUTER_MAX_ATTEMPT_COST_USD='<derived reserve or higher>'
export FORGE_OPENROUTER_MAX_BUDGET_USD=5
export FORGE_OPENROUTER_MAX_OUTBOUND_ATTEMPTS=10
```

`FORGE_OPENROUTER_ROUTING_POLICY` must explicitly set
`"allow_fallbacks": false`; omission or `true` fails activation.

### Derived reserve

The per-attempt reserve is derived, not chosen:

```
reserve = (PROMPT_TOKEN_BOUND / 1000) * INPUT_USD_PER_1K
        + (MAX_COMPLETION_TOKENS / 1000) * OUTPUT_USD_PER_1K
```

with `PROMPT_TOKEN_BOUND = 512`. Example at `$0.001` input and `$0.02` output
per 1K with 512 completion tokens: `$0.010752`. `preflight` prints the derived
value and fails if `FORGE_OPENROUTER_MAX_ATTEMPT_COST_USD` is below it.

## Commands

```bash
# 1. Offline proof (MockTransport; no credential, no network, no charge)
python scripts/forge_openrouter_preflight.py --mode offline \
  --receipt implementation/forge/book_iv/provider_live_preflight_1/r3/RECEIPT_OFFLINE_R3.json

# 2. Preflight (no inference). Must exit 0 before step 3.
python scripts/forge_openrouter_preflight.py --mode preflight

# 3. First controlled inference (operator-authorized; real HTTPS)
export FORGE_OPENROUTER_FORCE_CONTROLLED_LIVE=1
python scripts/forge_openrouter_preflight.py --mode controlled-live \
  --receipt implementation/forge/book_iv/provider_live_preflight_1/r3/RECEIPT_CONTROLLED_LIVE_R3.json
```

## Guarantees enforced at run time

- Only the eight genuine cases execute; adversarial cases are refused as
  offline-only.
- Real execution requires a spending ledger; there is no implicit ledger.
- The reserve is reserved before each attempt and retained on failure.
- Missing/invalid accounting halts immediately (no further transport calls).
- Reported cost above the reserve or spending above the finite budget halts.
- A response from a provider outside the approved routing order is refused.
- The receipt is persisted before match evaluation, so a mismatch is recorded.
