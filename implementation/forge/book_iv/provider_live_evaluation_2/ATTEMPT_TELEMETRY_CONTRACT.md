# Attempt Telemetry Contract — BA-50 R2 section 4

## Purpose

Introduce a narrowly scoped, redacted attempt observation record so live
inference failures against Nemotron can be diagnosed without retaining raw
protected prompts, reasoning traces, bearer credentials, or provider error
bodies.

## Implementation

`app/forge/adapters/openrouter.py`:

- New `AttemptTelemetry` dataclass (frozen=False, mutable for late field
  population) with `payload()` producing a fully redacted dictionary.
- `OpenRouterAdapter.last_attempt_telemetry` — populated after every
  `generate()` call, success or failure.
- `generate()` constructs `AttemptTelemetry` before the transport call with
  `requested_model` and `request_exposure_bytes`, then completes it after
  parsing:
  - **Success path**: HTTP status, billing established, reported cost,
    prompt/completion tokens, finish reason, visible completion size, latency.
  - **Failure path**: rejection stage (preflight/transport/parse/cancelled),
    safe normalized failure reason, latency.

## Telemetry fields

| Field | Type | Source | Redacted? |
|-------|------|--------|-----------|
| `case_id` | str \| None | caller-supplied (set by evaluation runner) | No — case identifier only |
| `attempt_id` | str \| None | gateway attempt identity | No — attempt identifier only |
| `http_status` | int \| None | response.status_code | No |
| `provider_generation_id` | str \| None | response body `id` field | No — generation id only |
| `requested_model` | str \| None | adapter config model | No — configured model slug |
| `returned_model` | str \| None | response body `model` | No — provider-resolved identity |
| `returned_provider` | str \| None | response body `provider` | No — downstream route identity |
| `request_exposure_bytes` | int \| None | serialized request byte bound | No |
| `prompt_tokens` | int \| None | usage.prompt_tokens | No |
| `completion_tokens` | int \| None | usage.completion_tokens | No |
| `reasoning_tokens` | int \| None | usage reasoning breakdown, if available | No |
| `visible_completion_size` | int \| None | len(response.text) | No |
| `finish_reason` | str \| None | choice.finish_reason | No |
| `billing_established` | bool | _parse_usage succeeded | No |
| `reported_cost_usd` | float \| None | usage.cost (rounded to 8dp) | No |
| `latency_seconds` | float \| None | monotonic clock delta (rounded to 6dp) | No |
| `rejection_stage` | str \| None | exception-derived stage label | No |
| `failure_reason` | str \| None | safe message from failure class | No |

## What is NOT retained

- Raw protected prompts or request content (only byte bound, never text)
- Reasoning traces or reasoning content
- Bearer credentials / API keys (redacted in `last_request`, never in telemetry)
- Provider error bodies (only safe failure-class message)
- Serialized gateway instructions or draft schema content

## Missing measurements

Fields that cannot be measured remain explicitly `None` or `0`; they are never
inferred. `reasoning_tokens` is populated only when the provider surfaces it
in the usage envelope; otherwise it is `None`.

## Synthetic debugging

For synthetic debugging only, the minimal redacted structured-draft fields
necessary to explain validator failures may be preserved. Diagnostic artifacts
are kept separate from production answer content.
