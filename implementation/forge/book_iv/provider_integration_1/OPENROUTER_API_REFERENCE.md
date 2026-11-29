# OPENROUTER_API_REFERENCE — BA-48

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Source:** Official OpenRouter API documentation
**Verification date:** 2026-11-29
**Contract:** `OPENROUTER_PROVIDER_CONTRACT_V1`

---

## 1. Official Documentation URLs

| Document | URL | Retrieved |
|---|---|---|
| OpenRouter Quickstart (API reference) | https://openrouter.ai/docs/quickstart | 2026-11-29 |
| OpenRouter model catalog | https://openrouter.ai/models | 2026-11-29 |

---

## 2. Chat Completions Request

**Endpoint:** `POST https://openrouter.ai/api/v1/chat/completions`
**Alternative (EU in-region):** `https://eu.openrouter.ai/api/v1/chat/completions`

### Authentication

`Authorization: Bearer <OPENROUTER_API_KEY>` header.

### Optional attribution headers (credential-free)

- `HTTP-Referer` — site URL for OpenRouter leaderboards
- `X-OpenRouter-Title` — site title for OpenRouter leaderboards

### Request body (OpenAI-compatible)

| Parameter | Type | Required | Notes |
|---|---|---|---|
| `model` | string | Yes | Model slug, e.g. `openai/gpt-4o`, `~openai/gpt-sol-latest` |
| `messages` | array | Yes | Chat messages (`{role, content}`) |
| `max_tokens` | integer | No | Maximum completion tokens |
| `response_format` | object | No | `{type: "json_schema", json_schema: {...}}` for structured output |
| `temperature` | number | No | Sampling temperature |
| `top_p` | number | No | Nucleus sampling |

The adapter sends `model`, `messages`, optional `max_tokens`, and optional
`response_format` (json_schema, strict). No temperature/top_p are sent.

---

## 3. Response Format

### Successful response (HTTP 200)

```json
{
  "id": "gen-...",
  "model": "openai/gpt-4o-2024-08-06",
  "choices": [
    {
      "index": 0,
      "message": {"role": "assistant", "content": "..."},
      "finish_reason": "stop"
    }
  ],
  "usage": {
    "prompt_tokens": 10,
    "completion_tokens": 20,
    "total_tokens": 30
  }
}
```

### Key fields consumed by the adapter

| Field | Type | Use |
|---|---|---|
| `choices[].message.content` | string | Response text; parsed as JSON when structured |
| `choices[].finish_reason` | string | Preserved in `LLMResponse.finish_reason` |
| `model` | string | Provider-resolved model identity (alias resolved to concrete) |
| `usage.prompt_tokens` | integer | Prompt token count |
| `usage.completion_tokens` | integer | Completion token count |
| `usage.total_tokens` | integer | Total token count |
| `usage.cost` | number | Provider-reported cost (USD) |

---

## 4. Error Response Format

OpenRouter returns HTTP error status codes with a JSON error body:

| Status | Meaning | Normalized as | Retryable |
|---|---|---|---|
| 401 | Invalid authentication | `authentication_failed` | No |
| 403 | Permission denied | `upstream_rejected` | No |
| 404 | Model not found | `upstream_rejected` | No |
| 422 | Invalid request | `invalid_request` | No |
| 429 | Rate limited | `rate_limited` | Yes, `Retry-After` header |
| 500–599 | Server error | `unavailable` | Yes |

---

## 5. Rate Limiting

Rate-limited responses (HTTP 429) include a `Retry-After` header (seconds).
The adapter preserves this as `ProviderRateLimitedError.retry_after_seconds`.
HTTP-date forms are not parsed and are treated as absent.

---

## 6. Structured Output

OpenRouter supports `response_format: {type: "json_schema", json_schema: {name, schema, strict}}`.
Not every model supports structured output; capability is model-dependent and
must be established by the selected model and routing policy. The adapter
advertises `structured_output` only when `config.structured_output` is `True`.

---

## 7. Privacy and Data Retention

OpenRouter's own handling, downstream inference provider handling, model-specific
restrictions, logging, retention, training use, and routing/fallback behavior
are documented separately. Privacy approval (`config.privacy_approved`) is
`False` by default and requires operator approval before real-provider use.

Do not assume privacy approval merely because OpenRouter supports a
privacy-related setting. Do not claim zero retention unless the selected route
actually establishes it.
