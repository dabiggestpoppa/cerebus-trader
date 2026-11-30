# BA-49 R2 — Technical readiness verdict

## Verdict

```
READY_FOR_OPERATOR_AUTHORIZED_LIVE_EXECUTION
```

Controlled-live is now a genuine execution engine, not a readiness printer. When
the full activation gate and explicit operator approval are present, it calls the
real provider through the governed gateway over the frozen synthetic dataset,
reserving spending before every attempt and aborting on unknown billing
exposure. This path is proven with `httpx.MockTransport`
(`test_authorized_execution_path_proven_with_mocktransport`).

## Demonstrated (offline, this change)

- Effective HTTPX timeout = `min(adapter, caller)` applied per attempt
  (`test_effective_timeout_is_min_of_configured_and_caller`,
  `test_actual_httpx_client_mocktransport_path`).
- True streamed consumption, early `Content-Length` rejection, cutoff, response
  and client cleanup, stream-read timeout normalization
  (`test_streaming_cutoff_stops_at_configured_limit`,
  `test_early_content_length_rejection_without_reading`,
  `test_stream_read_timeout_normalized_to_provider_timeout`,
  `test_response_is_closed_on_parse_error`,
  `test_client_created_and_closed_once_per_attempt`).
- Exact approved model, reject unapproved request/returned model, provider
  routing with fallback disabled
  (`test_unauthorized_request_model_rejected`,
  `test_returned_model_mismatch_rejected`,
  `test_provider_routing_policy_sent_and_fallback_disabled`).
- Activation cannot be bypassed by an injected transport; all 11 requirements
  enforced (`test_injected_transport_cannot_bypass_privacy_approval`,
  `test_missing_activation_requirement_rejected`).
- Honest accounting; genuine zero accepted; conservative reserve; failed-attempt
  exposure retained; halt on unknown billing
  (`test_missing_cost_rejected`,
  `test_negative_nan_infinity_cost_rejected`,
  `test_genuine_reported_zero_cost_accepted`,
  `test_conservative_spending_reservation_halts`,
  `test_failed_attempt_retains_reserved_exposure`,
  `test_halt_on_unknown_billing_exposure`).
- Real monotonic timing and post-transport cancellation with no published draft
  (`test_real_monotonic_gateway_timing`,
  `test_total_evaluation_duration_is_real`,
  `test_cancellation_after_transport_does_not_publish_draft`).
- Structured completeness (`test_truncated_finish_reason_rejected_even_when_json_parses`,
  `test_missing_finish_reason_rejected_not_defaulted_to_stop`,
  `test_error_envelope_rejected_as_completion`).
- The complete runner traverses context -> gateway -> adapter -> transport ->
  draft guard -> IV.5 -> Book V, 16/16 cases matched
  (`test_offline_runner_through_mocktransport_complete`,
  `RECEIPT_OFFLINE.json`).

## Not demonstrated here (by directive)

- **No request was placed against OpenRouter.** The controlled-live engine was
  exercised only through `httpx.MockTransport`.
- A genuine provider measurement is still required to close EV-GATE-01.

## Open gates

| Gate | Status | Reason |
| --- | --- | --- |
| EV-GATE-01 | OPEN | pending genuine provider evaluation and signed approval |
| EV-GATE-02 | OPEN | pending owner closure |
| BG-C | BLOCKED | unchanged |

## Frozen integrity

The frozen `app/forge/ask_cerebus/llm_gateway` tree is byte-identical to its
pinned identity; the gateway accounting contract is not modified. Book I-II,
IV.1-IV.6, providers, answer contracts and Book V contracts are untouched. The
two frozen-integrity guards were extended only to recognize additive Book IV
`app/forge/adapters/evaluation.py` and the additive evidence directory
`implementation/forge/book_iv/provider_live_preflight_1/`.
