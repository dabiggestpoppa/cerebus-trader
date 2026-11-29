# ACCEPTANCE — BA-48 OpenRouter Transport Adapter

**Repository:** `dabiggestpoppa/cerebus-trader` · **Branch:** `forge`
**Contract:** `OPENROUTER_PROVIDER_CONTRACT_V1`
**Mode:** Offline, mocked HTTP; no paid provider calls

---

## 1. Acceptance Inventory

The following named tests cover the acceptance inventory. Collected test count
is derived from `pytest --collect-only` (see §2). No placeholders, skips,
xfails, or assertion-free drivers.

### Adapter conformance

| # | Test name | Covers |
|---|---|---|
| 1 | `test_adapter_conforms_to_frozen_llm_provider_port` | LLMProvider port conformance |
| 2 | `test_adapter_contract_is_versioned` | Versioned contract ID |

### Disabled configuration

| # | Test name | Covers |
|---|---|---|
| 3 | `test_disabled_adapter_fails_closed_before_any_call` | Disabled → fail closed |
| 4 | `test_disabled_adapter_health_is_unavailable_without_network` | Health is pure, unavailable |

### Missing secret

| # | Test name | Covers |
|---|---|---|
| 5 | `test_missing_api_key_fails_closed` | Missing key → fail closed |
| 6 | `test_missing_model_fails_closed` | Missing model → fail closed |

### Explicit model selection

| # | Test name | Covers |
|---|---|---|
| 7 | `test_explicit_model_is_sent_and_preserved` | Model sent and provider identity preserved |

### Correct request construction

| # | Test name | Covers |
|---|---|---|
| 8 | `test_request_uses_post_to_chat_completions_endpoint` | POST to /chat/completions |
| 9 | `test_request_body_contains_prompt_model_and_messages` | Prompt/model/messages in body |
| 10 | `test_max_completion_tokens_mapped_to_max_tokens` | max_tokens mapping |

### Authentication header handling

| # | Test name | Covers |
|---|---|---|
| 11 | `test_authorization_header_is_bearer_and_secret_is_not_leaked` | Bearer header, no leakage |

### Structured schema request

| # | Test name | Covers |
|---|---|---|
| 12 | `test_structured_output_sends_response_format_json_schema` | json_schema request |

### Unsupported capability

| # | Test name | Covers |
|---|---|---|
| 13 | `test_structured_output_without_capability_refuses` | Capability refusal |

### Valid response normalization

| # | Test name | Covers |
|---|---|---|
| 14 | `test_valid_response_normalizes_to_llm_response` | Normalized LLMResponse |

### Actual model identity

| # | Test name | Covers |
|---|---|---|
| 15 | `test_preserves_provider_resolved_model_identity` | Provider model identity |

### Prompt/completion token accounting

| # | Test name | Covers |
|---|---|---|
| 16 | `test_usage_is_taken_from_provider_report` | Provider-reported usage |

### Missing usage

| # | Test name | Covers |
|---|---|---|
| 17 | `test_missing_usage_does_not_crash_and_is_not_authoritative` | Zero, not authoritative |

### Missing cost

| # | Test name | Covers |
|---|---|---|
| 18 | `test_missing_cost_is_zero_and_not_authoritative` | Zero cost, not authoritative |

### Malformed JSON

| # | Test name | Covers |
|---|---|---|
| 19 | `test_malformed_json_body_is_refused` | Malformed body refused |
| 20 | `test_non_json_content_type_is_refused` | Non-JSON content type refused |

### Missing response content

| # | Test name | Covers |
|---|---|---|
| 21 | `test_structured_output_with_missing_content_is_refused` | Missing structured content |

### Truncated completion

| # | Test name | Covers |
|---|---|---|
| 22 | `test_truncated_completion_preserves_finish_reason_length` | Truncated → malformed |

### Timeout normalization

| # | Test name | Covers |
|---|---|---|
| 23 | `test_timeout_normalizes_to_provider_timeout_error` | Timeout → timeout error |

### Rate-limit normalization

| # | Test name | Covers |
|---|---|---|
| 24 | `test_rate_limit_normalizes_to_provider_rate_limited_error` | 429 → rate_limited |

### Retry-After handling

| # | Test name | Covers |
|---|---|---|
| 25 | `test_retry_after_is_preserved_when_supplied` | Retry-After preserved |
| 26 | `test_retry_after_absent_when_not_supplied` | Retry-After absent |

### Non-retryable authentication error

| # | Test name | Covers |
|---|---|---|
| 27 | `test_authentication_failed_is_non_retryable` | 401 → non-retryable |

### Provider unavailable

| # | Test name | Covers |
|---|---|---|
| 28 | `test_server_error_normalizes_to_unavailable` | 5xx → unavailable |

### Cancellation before transport

| # | Test name | Covers |
|---|---|---|
| 29 | `test_cancellation_before_transport_raises_cancelled` | Pre-call cancel |

### Actual supported cancellation behaviour

| # | Test name | Covers |
|---|---|---|
| 30 | `test_cannot_interrupt_in_flight_sync_request_bounded_by_timeout` | Sync cancellation limitation |

### Pure health inspection

| # | Test name | Covers |
|---|---|---|
| 31 | `test_health_is_pure_and_side_effect_free` | Health is pure |
| 32 | `test_health_unavailable_when_misconfigured_without_network` | Health unavailable, no network |

### No network during import

| # | Test name | Covers |
|---|---|---|
| 33 | `test_module_import_performs_no_network` | Import is side-effect-free |
| 34 | `test_construction_performs_no_network` | Construction is side-effect-free |

### No secret leakage

| # | Test name | Covers |
|---|---|---|
| 35 | `test_no_secret_in_exception_details_or_redacted_summary` | No key in errors |
| 36 | `test_request_contains_no_secret_in_loggable_places` | No key in URL |

### No hidden adapter retries

| # | Test name | Covers |
|---|---|---|
| 37 | `test_no_hidden_adapter_retries_on_failure` | Single attempt on failure |
| 38 | `test_transport_is_called_once_per_generate` | One call per generate |

### Environment configuration

| # | Test name | Covers |
|---|---|---|
| 39 | `test_config_from_environment_defaults_disabled` | Defaults disabled |
| 40 | `test_config_from_environment_reads_values` | Reads env values |
| 41 | `test_build_openrouter_adapter_returns_adapter` | Builder returns adapter |

### Frozen failure classes

| # | Test name | Covers |
|---|---|---|
| 42 | `test_normalization_covers_frozen_failure_classes` | Taxonomy coverage |

---

## 2. Collected Test Count

| File | Collected | Passed |
|---|---|---|
| `tests/test_forge_openrouter_adapter.py` | 42 | 42 |
| `tests/test_forge_openrouter_e2e.py` | 13 | 13 |
| **Total** | **55** | **55** |

Derived via `pytest --collect-only tests/test_forge_openrouter_adapter.py tests/test_forge_openrouter_e2e.py`.

---

## 3. E2E Integration Inventory (Gateway → Adapter → IV.5)

### Gateway retry authority

| # | Test name |
|---|---|
| 28a | `test_gateway_retry_authority_retryable_then_succeeds` |
| 28b | `test_gateway_retry_authority_non_retryable_fails_closed` |

### Conservative budget enforcement

| # | Test name |
|---|---|
| 29 | `test_budget_refused_before_provider_call` |

### Offline end-to-end validated answer

| # | Test name |
|---|---|
| 30 | `test_offline_end_to_end_validated_answer` |

### Unsupported evidence refusal

| # | Test name |
|---|---|
| 31 | `test_provider_cannot_bypass_iv5_unsupported_evidence` |

### Unauthorized citation refusal

| # | Test name |
|---|---|
| 32 | `test_unauthorized_citation_refused` |

### Historical/current distinction

| # | Test name |
|---|---|
| 33 | `test_historical_evidence_not_presented_as_current` |

### Governed refusal rendering

| # | Test name |
|---|---|
| 34 | `test_governed_refusal_rendering_is_bounded` |

### Provider-originated current-authority isolation

| # | Test name |
|---|---|
| 35 | `test_provider_originated_answer_sets_current_authority_contract` |

### Explicit live-activation prohibition

| # | Test name |
|---|---|
| 36a | `test_disabled_adapter_produces_governed_unavailability` |
| 36b | `test_missing_credential_cannot_activate_provider` |
| 36c | `test_explicit_model_configuration_required` |
| 36d | `test_no_live_endpoint_is_contacted_without_activation` |

---

## 4. Prohibitions (Standing)

- No paid provider calls.
- No real protected corpus transmission.
- No live credentials.
- No production deployment.
- No live market-data activation.
- No automatic retry inside the adapter.
- No production route active by default.
