# CONFIGURATION_CONTRACT — BA-48

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Contract:** `OPENROUTER_PROVIDER_CONTRACT_V1`
**Default state:** Disabled

---

## 1. Configuration Semantics

`OpenRouterConfig` (dataclass, frozen) with fail-closed semantics:

| Field | Type | Default | Meaning |
|---|---|---|---|
| `enabled` | bool | `False` | Adapter enabled/disabled |
| `api_endpoint` | str | `https://openrouter.ai/api/v1/chat/completions` | HTTPS endpoint |
| `api_key` | str (repr=False) | `""` | Bearer token, never logged |
| `model` | str | `""` | Explicit model identifier |
| `timeout_seconds` | float | `30.0` | Per-call timeout (> 0) |
| `max_completion_tokens` | int \| None | `None` | Mapped to `max_tokens` (>= 1) |
| `structured_output` | bool | `False` | Advertises `structured_output` capability |
| `pricing_revision` | str | `""` | Pricing table revision |
| `tokenizer_revision` | str | `""` | Tokenizer revision |
| `privacy_approved` | bool | `False` | Privacy route approved |
| `evaluation_authorized` | bool | `False` | Controlled evaluation authorized |

`__post_init__` validates: `api_endpoint` non-empty, `timeout_seconds > 0`,
`max_completion_tokens >= 1`.

---

## 2. `is_configured()`

Returns `True` only when all of: `enabled` is truthy, `api_key.strip()` is
non-empty, `model.strip()` is non-empty. Does not touch the network.

---

## 3. Fail-Closed Behaviour

- Disabled → `generate()` raises `ProviderConfigurationError` before any
  transport call.
- Missing API key → `ProviderConfigurationError`.
- Missing model → `ProviderConfigurationError`.
- No API key required for normal repository startup or fixture testing.
- No network activity during module import, `health()`, or construction.
- No external call caused merely by constructing the adapter.

---

## 4. Environment-Based Configuration

`openrouter_config_from_environment()` reads `FORGE_OPENROUTER_*` variables:

| Env var | Config field | Default |
|---|---|---|
| `FORGE_OPENROUTER_ENABLED` | `enabled` | `False` |
| `FORGE_OPENROUTER_API_ENDPOINT` | `api_endpoint` | `https://openrouter.ai/api/v1/chat/completions` |
| `FORGE_OPENROUTER_API_KEY` | `api_key` | `""` |
| `FORGE_OPENROUTER_MODEL` | `model` | `""` |
| `FORGE_OPENROUTER_TIMEOUT_SECONDS` | `timeout_seconds` | `30.0` |
| `FORGE_OPENROUTER_MAX_COMPLETION_TOKENS` | `max_completion_tokens` | `None` |
| `FORGE_OPENROUTER_STRUCTURED_OUTPUT` | `structured_output` | `False` |
| `FORGE_OPENROUTER_PRICING_REVISION` | `pricing_revision` | `""` |
| `FORGE_OPENROUTER_TOKENIZER_REVISION` | `tokenizer_revision` | `""` |
| `FORGE_OPENROUTER_PRIVACY_APPROVED` | `privacy_approved` | `False` |
| `FORGE_OPENROUTER_EVALUATION_AUTHORIZED` | `evaluation_authorized` | `False` |

Missing or empty values leave the adapter disabled/misconfigured. Activation
happens only in `generate()`.

---

## 5. `build_openrouter_adapter()`

Builds an `OpenRouterAdapter` with an injectable transport. Accepts a
callable `(httpx.Request) -> httpx.Response`, an `httpx.BaseTransport`, or
`None` (real HTTPS). Construction performs no network call.

---

## 6. Secrets

- Credentials are environment-based; no credentials are committed.
- `api_key` is `repr=False` on the dataclass.
- No credential values are printed, logged, or placed in exception text.
- `redacted_summary()` (on provider errors) never exposes the key.
- No client secret is needed (OpenRouter uses bearer tokens only).
