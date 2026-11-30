# BA-49 R2 — Operator runbook

## 0. Never use a suspected-exposed credential

If any OpenRouter key may have been exposed, revoke/rotate it in the OpenRouter
dashboard first. Use only a **fresh, restricted** key for the evaluation. Never
paste a key into chat, a commit, `.dev.vars`, or a receipt.

## 1. Provide configuration (environment only)

| Variable | Meaning | Required for live |
| --- | --- | --- |
| `FORGE_OPENROUTER_ENABLED` | enables the adapter | yes (`true`) |
| `FORGE_OPENROUTER_API_KEY` | fresh restricted key | yes |
| `FORGE_OPENROUTER_MODEL` | exact approved model (not `unknown`) | yes |
| `FORGE_OPENROUTER_API_ENDPOINT` | allowlisted HTTPS endpoint | yes |
| `FORGE_OPENROUTER_PRIVACY_APPROVED` | product privacy approval | yes (`true`) |
| `FORGE_OPENROUTER_EVALUATION_AUTHORIZED` | evaluation authorization | yes (`true`) |
| `FORGE_OPENROUTER_PRICING_REVISION` | pricing revision identifier | yes |
| `FORGE_OPENROUTER_TOKENIZER_REVISION` | tokenizer revision identifier | yes |
| `FORGE_OPENROUTER_MAX_COMPLETION_TOKENS` | positive bounded completion limit | yes |
| `FORGE_OPENROUTER_ROUTING_POLICY` | JSON `provider` routing object | yes |
| `FORGE_OPENROUTER_MAX_ATTEMPT_COST_USD` | conservative per-attempt reserve | yes (> 0) |
| `FORGE_OPENROUTER_APPROVED_RETURNED_MODELS` | approved provider-resolved aliases | optional (comma-separated) |
| `FORGE_OPENROUTER_FORCE_CONTROLLED_LIVE` | explicit operator execution approval | yes (`1`) for controlled-live |

Budget envelope (proposed, not authorized spending):

- `FORGE_OPENROUTER_MAX_BUDGET_USD` default `5.0`
- `FORGE_OPENROUTER_MAX_OUTBOUND_ATTEMPTS` default `10`
- attempts per case: `1`
- completion tokens: `FORGE_OPENROUTER_MAX_COMPLETION_TOKENS`

## 2. Validate without inference

```bash
python scripts/forge_openrouter_preflight.py --mode preflight
```

Must print `OK: preflight: every live-activation and spending requirement is satisfied`.

## 3. Prove the runner offline

```bash
python scripts/forge_openrouter_preflight.py --mode offline
```

Must print `OK: offline evaluation: 16 cases matched`.

## 4. Execute controlled-live (separately authorized)

Only after product-operator approval of live activation and explicit execution
approval:

```bash
export FORGE_OPENROUTER_FORCE_CONTROLLED_LIVE=1
python scripts/forge_openrouter_preflight.py --mode controlled-live
```

This performs real inference through the governed gateway over the **frozen
synthetic dataset only**. It reserves spending before each attempt, caps
outbound attempts and completion tokens, and aborts on unknown billing
exposure. It never sends protected corpus material.

## 5. Record the outcome

The receipt (add `--receipt PATH`) records per-case observations, expected
outcomes, attempt count, reserved/spent exposure, provider-reported cost and
validation results. No prompts, credentials or provider bodies are recorded.
