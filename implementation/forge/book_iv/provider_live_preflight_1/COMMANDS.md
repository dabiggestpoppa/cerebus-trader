# BA-49 R2 — Exact executable commands

Run from the repository root (`cerebus-trader/`). On Windows use
`$env:PYTHONPATH="."` or prefix `PYTHONPATH=.` as shown.

## Acceptance + provider suites

```bash
python -m pytest tests/test_forge_openrouter_r2.py -q
python -m pytest tests/test_forge_openrouter_adapter.py tests/test_forge_openrouter_e2e.py -q
```

## Offline evaluation (no credential, no network)

```bash
python scripts/forge_openrouter_preflight.py --mode offline
python scripts/forge_openrouter_preflight.py --mode offline \
  --receipt implementation/forge/book_iv/provider_live_preflight_1/RECEIPT_OFFLINE.json
```

The offline run executes the exact runner used by controlled-live, through
`httpx.MockTransport`, across the 16-case synthetic dataset.

## Preflight (validates every live requirement; no inference)

```bash
python scripts/forge_openrouter_preflight.py --mode preflight
```

Exit 20-style fail-closed: returns 1 and lists every unmet requirement when any
of enabled / api key / model / endpoint / privacy / evaluation / pricing /
tokenizer / completion-token / routing / per-attempt cost is missing.

## Controlled-live (operator gated; performs real inference)

Requires the full activation gate **and** explicit operator approval:

```bash
export FORGE_OPENROUTER_ENABLED=true
export FORGE_OPENROUTER_API_KEY=...            # fresh restricted key; never commit
export FORGE_OPENROUTER_MODEL=...
export FORGE_OPENROUTER_PRIVACY_APPROVED=true
export FORGE_OPENROUTER_EVALUATION_AUTHORIZED=true
export FORGE_OPENROUTER_PRICING_REVISION=...
export FORGE_OPENROUTER_TOKENIZER_REVISION=...
export FORGE_OPENROUTER_MAX_COMPLETION_TOKENS=256
export FORGE_OPENROUTER_ROUTING_POLICY='{"order":["..."],"allow_fallbacks":false}'
export FORGE_OPENROUTER_MAX_ATTEMPT_COST_USD=0.5
export FORGE_OPENROUTER_FORCE_CONTROLLED_LIVE=1

python scripts/forge_openrouter_preflight.py --mode controlled-live
```

Without `FORGE_OPENROUTER_FORCE_CONTROLLED_LIVE=1` the harness refuses and makes
no inference request. **During BA-49 R2 this mode was never invoked against
OpenRouter.** Its execution path is proven with `httpx.MockTransport` by
`tests/test_forge_openrouter_r2.py::test_authorized_execution_path_proven_with_mocktransport`.

## Full repository regression

```bash
python -m pytest -q
```
