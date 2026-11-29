# PROVIDER_CONTRACT — BA-48 OpenRouter Transport Adapter

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**BA:** BA-48 — GLX FORGE Build Agent #48, Book IV.4 OpenRouter Provider Integration
**Contract ID:** `OPENROUTER_PROVIDER_CONTRACT_V1`
**Status:** Implemented, offline-verified, CI-green

---

## 1. Purpose

This document defines the versioned transport contract for the OpenRouter
concrete LLM provider adapter. The adapter implements the frozen Book II
`LLMProvider` port and is owned by Book IV (Bloc IV.4). It performs exactly one
provider attempt per `generate()` call and never retries, falls back, or
escalates entitlement.

---

## 2. Port Boundary

The adapter consumes the frozen Book II LLM port (`app/forge/providers/llm.py`):

| Element | Contract |
|---|---|
| Port | `LLMProvider` (runtime_checkable protocol) |
| Request | `LLMRequest(prompt: str, model: str = "unknown", response_schema: Mapping \| None = None)` |
| Response | `LLMResponse(text, model, usage: LLMUsage, structured, finish_reason)` |
| Usage | `LLMUsage(prompt_tokens, completion_tokens, total_tokens, cost_usd)` |
| Capabilities | `CAPABILITY_STRUCTURED_OUTPUT = "structured_output"` |
| Errors | Eight frozen classes in `app/forge/providers/errors.py` |
| Cancellation | `ProviderCancelledError` (control flow, outside taxonomy) |
| Health | `ProviderHealth(healthy \| degraded \| unavailable)`, pure |

**No competing LLM interface is introduced.** The adapter is one implementation
of the frozen port, replaceable without domain changes (Ch II.5.10).

---

## 3. Module Location

| Artifact | Path |
|---|---|
| Adapter module | `app/forge/adapters/openrouter.py` |
| Adapter package init | `app/forge/adapters/__init__.py` |
| Adapter unit tests | `tests/test_forge_openrouter_adapter.py` |
| E2E integration tests | `tests/test_forge_openrouter_e2e.py` |

The adapter is deliberately **not** inside `app.forge.providers` (Book II,
which bans HTTP clients) and **not** inside
`app.forge.ask_cerebus.llm_gateway` (IV.1 frozen-integrity test bans HTTP
imports there; tests `test_a56`/`test_a57` enforce the boundary).

---

## 4. Configuration

`OpenRouterConfig` fields (all fail-closed; disabled by default):

| Field | Meaning | Default |
|---|---|---|
| `enabled` | Adapter enabled/disabled | `False` |
| `api_endpoint` | OpenRouter endpoint URL | `https://openrouter.ai/api/v1/chat/completions` |
| `api_key` | Bearer token (redacted from repr) | `""` |
| `model` | Explicit model identifier | `""` |
| `timeout_seconds` | Per-call timeout | `30.0` |
| `max_completion_tokens` | Mapped to `max_tokens` | `None` |
| `structured_output` | Advertises `structured_output` capability | `False` |
| `pricing_revision` | Pricing table revision | `""` |
| `tokenizer_revision` | Tokenizer revision | `""` |
| `privacy_approved` | Privacy route approved | `False` |
| `evaluation_authorized` | Controlled evaluation authorized | `False` |

`is_configured()` returns `True` only when enabled + key + model are all
present. Missing/invalid configuration fails closed in `generate()` with
`ProviderConfigurationError`.

Configuration is built from `FORGE_OPENROUTER_*` environment variables via
`openrouter_config_from_environment()`. No credentials are committed, logged,
or printed.

---

## 5. Transport Behaviour

- **Exactly one attempt** per `generate()`. `calls` increments once; no retry
  loop exists.
- **HTTPS only**, redirects disabled (`follow_redirects=False`) so credentials
  are never forwarded to an arbitrary redirect target.
- **Injectable transport**: constructor accepts a callable
  `(httpx.Request) -> httpx.Response`, an `httpx.BaseTransport`, or `None`
  (real HTTPS via `httpx.Client`). Construction performs no network call.
- **Bounded response size**: bodies over `MAX_RESPONSE_BYTES` (8 MiB) are
  refused as `unknown`.
- **Pre-call cancellation**: `cancel()` is checked before the transport call.
  In-flight synchronous requests cannot be interrupted mid-flight; they are
  bounded by `timeout_seconds`.
- **Validated content type and response shape**: non-JSON content types,
  missing/empty `choices`, missing `message.content` for structured requests,
  and unparseable JSON all raise `ProviderMalformedResponseError`.

---

## 6. Authentication

- `Authorization: Bearer <api_key>` header.
- The key travels only in the header, never in the URL, logs, exception text,
  or `redacted_summary()`.
- Optional credential-free attribution headers (`HTTP-Referer`,
  `X-OpenRouter-Title`) are sent for OpenRouter leaderboards.

---

## 7. Structured Output

When `request.response_schema` is not `None`, the adapter sends
`response_format: {type: json_schema, json_schema: {name, schema, strict: true}}`.
Structured output is advertised via `capabilities()` only when
`config.structured_output` is `True`. Requesting structured output without the
capability raises `ProviderInvalidRequestError`. Structured responses are
parsed from `message.content` as JSON; malformed/truncated/empty content raises
`ProviderMalformedResponseError`.

---

## 8. Error Normalization

Provider and transport failures map into the frozen Book II taxonomy:

| Provider/Transport | Normalized Error | Retryable | Retry-After |
|---|---|---|---|
| HTTP 429 | `ProviderRateLimitedError` | Yes | Preserved |
| HTTP 401 | `ProviderAuthenticationFailedError` | No | — |
| HTTP 403 | `ProviderUpstreamRejectedError` | No | — |
| HTTP 404 (model) | `ProviderUpstreamRejectedError` | No | — |
| HTTP 400/422 | `ProviderInvalidRequestError` | No | — |
| HTTP 5xx | `ProviderUnavailableError` | Yes | — |
| Other 4xx | `ProviderUnknownError` | No | — |
| `httpx.TimeoutException` | `ProviderTimeoutError` | Yes | — |
| `httpx.NetworkError` | `ProviderUnavailableError` | Yes | — |
| Other `httpx.HTTPError` | `ProviderUnknownError` | No | — |
| Malformed body/shape | `ProviderMalformedResponseError` | No | — |

Retryability is preserved accurately; `Retry-After` is preserved for rate
limits. No automatic retry occurs inside the adapter. Raw provider error bodies
never appear in consumer-facing messages.

---

## 9. Token and Cost Accounting

Usage is taken from the provider-reported `usage` object:

| Field | Source | Missing behavior |
|---|---|---|
| `prompt_tokens` | `usage.prompt_tokens` | `0` (not authoritative) |
| `completion_tokens` | `usage.completion_tokens` | `0` (not authoritative) |
| `total_tokens` | `usage.total_tokens` or sum | `0` (not authoritative) |
| `cost_usd` | `usage.cost` | `0.0` (not authoritative) |

Missing usage or cost collapses to zero rather than being fabricated; it is
never presented as billing truth. Cost basis (`AUTHORITATIVE` vs
`PROVIDER_REPORTED` vs `UNKNOWN`) is owned by the gateway, not the adapter.

---

## 10. Privacy and Data Governance

- All transport fixtures in tests are synthetic.
- No protected CEREBUS corpus may leave the local environment.
- The adapter logs no prompts, credentials, or provider bodies.
- `privacy_approved` and `evaluation_authorized` are `False` by default; the
  controlled live-evaluation configuration remains disabled until operator
  approval.

---

## 11. Relationship to Gateway

The adapter is wired into `GatewayService` by Book IV composition. The gateway
owns retries, fallback, deadlines, budgets, and routing policy. The adapter
never independently escalates entitlement or authorization. No production route
becomes active by default.
