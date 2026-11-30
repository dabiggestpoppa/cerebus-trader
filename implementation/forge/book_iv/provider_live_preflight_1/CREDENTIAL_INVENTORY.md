# BA-49 R2 — Redacted credential inventory

No credential value is printed, tested, copied or used.

## Search performed (repository scope: `cerebus-trader/`)

- Pattern `sk-or-v1-...` across tracked source, docs, JSON, env templates and
  history (`git log --all -S 'sk-or-v1-'`): **no matches**.
- Pattern `sk-or-...` (broader) matches only obvious **non-secret test
  placeholders**, never a real key shape:

| File | Status | Nature | Committed? |
| --- | --- | --- | --- |
| `tests/test_forge_openrouter_adapter.py` | tracked | placeholders such as `sk-or-test-secret`, `sk-or-SECRET_VALUE`, `sk-or-env-key` used to prove redaction | yes (test fixtures; not credentials) |
| `tests/test_forge_openrouter_e2e.py` | tracked | placeholders such as `sk-or-e2e-secret`, `sk-or-test` | yes (test fixtures; not credentials) |
| `app/forge/adapters/evaluation.py` | new (this change) | `sk-or-offline-synthetic-not-a-credential` — explicit synthetic marker | will be committed (not a credential) |
| `.env.example` | tracked | contains no OpenRouter key | yes (empty template) |

## Committed-history exposure

`git log --all -S 'sk-or-v1-'` returned **no commits**, so no real-shaped
OpenRouter key was ever introduced into this repository's history per the
available clone. No history rewrite is performed or required here.

## Assessment

- **No OpenRouter credential is committed or present in tracked project files.**
- The "previously reported suspected hardcoded credential" is **not present in
  this repository**. If it exists outside this repository (operator-side), it
  remains an operator dependency and must be treated as exposed.

## Required operator action

1. **Revoke/rotate** any suspected key in the OpenRouter dashboard. Do not reuse
   it anywhere.
2. Issue a **fresh, restricted** key dedicated to CEREBUS evaluation.
3. Provide it only via `FORGE_OPENROUTER_API_KEY` in the operator environment
   (never in git, `.dev.vars`, receipts, logs or chat).
4. Re-run `--mode preflight`, then (separately authorized) `--mode controlled-live`.

No credential was used to produce this change or its evidence.
