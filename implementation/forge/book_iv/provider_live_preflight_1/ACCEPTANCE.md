# BA-49 R2 — Acceptance inventory

**47 new collected test nodes** in `tests/test_forge_openrouter_r2.py`. No skips,
no xfails, no assertion-free drivers. All are network-free (the HTTPX client path
uses `httpx.MockTransport`; the runner uses injected transports).

`python -m pytest tests/test_forge_openrouter_r2.py -q` -> **47 passed**.
The original provider suites (`test_forge_openrouter_adapter.py`,
`test_forge_openrouter_e2e.py`) remain **55 passed**.

| # | Driver | Requirement |
| --- | --- | --- |
| 1 | `test_actual_httpx_client_mocktransport_path` | R2.1 actual `httpx.Client` path |
| 2 | `test_effective_timeout_is_min_of_configured_and_caller` | R2.1 effective timeout = min(config, caller) |
| 3 | `test_streaming_cutoff_stops_at_configured_limit` | R2.2 stream cutoff |
| 4 | `test_early_content_length_rejection_without_reading` | R2.2 early Content-Length rejection |
| 5 | `test_stream_read_timeout_normalized_to_provider_timeout` | R2.2 stream-read timeout normalization |
| 6 | `test_response_is_closed_on_parse_error` | R2.2 response cleanup on error |
| 7 | `test_client_created_and_closed_once_per_attempt` | R2.2 client cleanup |
| 8 | `test_unauthorized_request_model_rejected` | R2.3 unauthorized model |
| 9 | `test_default_unknown_model_never_sent` | R2.3 default `"unknown"` rejected/never sent |
| 10 | `test_returned_model_mismatch_rejected` | R2.3 returned model mismatch |
| 11 | `test_approved_returned_model_alias_accepted` | R2.3 approved alias |
| 12 | `test_provider_routing_policy_sent_and_fallback_disabled` | R2.3 provider routing / no fallback |
| 13 | `test_injected_transport_cannot_bypass_privacy_approval` | R2.4 injected transport cannot bypass activation |
| 14 | `test_injected_transport_cannot_bypass_evaluation_authorization` | R2.4 evaluation authorization |
| 15 | `test_missing_activation_requirement_rejected` (×6) | R2.4 missing routing/tokenizer/pricing/completion/cost/model |
| 16 | `test_missing_usage_rejected` | R2.5 missing usage |
| 17 | `test_missing_cost_rejected` | R2.5 missing cost |
| 18 | `test_negative_nan_infinity_cost_rejected` (×5) | R2.5 negative/NaN/∞ cost |
| 19 | `test_boolean_cost_rejected` | R2.5 boolean cost |
| 20 | `test_invalid_token_accounting_rejected` (×3) | R2.5 inconsistent totals / negative / bool tokens |
| 21 | `test_genuine_reported_zero_cost_accepted` | R2.5 genuine zero |
| 22 | `test_truncated_finish_reason_rejected_even_when_json_parses` | R2.7 truncated completion |
| 23 | `test_missing_finish_reason_rejected_not_defaulted_to_stop` | R2.7 missing finish reason |
| 24 | `test_error_envelope_rejected_as_completion` | R2.7 error envelope |
| 25 | `test_real_monotonic_gateway_timing` | R2.6 real monotonic latency + deadline |
| 26 | `test_total_evaluation_duration_is_real` | R2.6 total evaluation duration |
| 27 | `test_cancellation_after_transport_does_not_publish_draft` | R2.6 no publication of cancelled result |
| 28 | `test_aggregate_attempt_cap_halts` | R2.5 aggregate attempt cap |
| 29 | `test_conservative_spending_reservation_halts` | R2.5 conservative reservation |
| 30 | `test_failed_attempt_retains_reserved_exposure` | R2.5 failed attempt may still be charged |
| 31 | `test_halt_on_unknown_billing_exposure` | R2.5 halt on unknown billing |
| 32 | `test_offline_runner_through_mocktransport_complete` | R2.8 complete runner through MockTransport |
| 33 | `test_live_execution_denied_without_approval` | R2.8 live denied without approval |
| 34 | `test_authorized_execution_path_proven_with_mocktransport` | R2.8 authorized path proven with MockTransport |
| 35 | `test_current_iv5_validation_and_citation_containment` | R2.10 IV.5 + citation containment |
| 36 | `test_provider_error_and_timeout_refusals_are_bounded` | R2.10 bounded operational refusals |

Parametrization expands 3 driver functions into 14 nodes, so the module collects
35 functions as **47 nodes**.

## Corrected historical expectations

The following prior assertions encoded a defective contract and were corrected:

- `tests/test_forge_openrouter_adapter.py::test_missing_usage_is_rejected_not_fabricated`
  (was: missing usage accepted with zero tokens and `UNKNOWN_COST_USD = -1.0`).
- `tests/test_forge_openrouter_adapter.py::test_missing_cost_is_rejected_not_zeroed`
  (was: missing cost accepted as `-1.0`).
- Both suites now supply a complete synthetic live-activation gate, because an
  enabled adapter requires it and an injected transport cannot bypass it.
- Mock responses now carry honest `usage.cost`, because missing cost is rejected.
