"""OpenRouter transport adapter tests (BA-48 acceptance drivers 1-27).

All tests are offline: the adapter is exercised through an injectable transport
that returns synthetic httpx responses. No real provider call, no credential,
no network.
"""

from __future__ import annotations

from dataclasses import replace

import httpx
import json
import socket

import pytest

from app.forge.adapters.openrouter import (
    DEFAULT_API_ENDPOINT,
    OPENROUTER_PROVIDER_CONTRACT_V1,
    AttemptPricing,
    AttemptTelemetry,
    OpenRouterAdapter,
    OpenRouterConfig,
    SpendingLedger,
    UnknownBillingExposure,
    build_openrouter_adapter,
    missing_live_activation_requirements,
    openrouter_config_from_environment,
)
from app.forge.providers.errors import (
    FAILURE_CLASSES,
    ProviderAuthenticationFailedError,
    ProviderCancelledError,
    ProviderConfigurationError,
    ProviderInvalidRequestError,
    ProviderMalformedResponseError,
    ProviderRateLimitedError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    ProviderUnknownError,
    ProviderUpstreamRejectedError,
)
from app.forge.providers.fakes import SimulatedClock
from app.forge.providers.llm import (
    CAPABILITY_STRUCTURED_OUTPUT,
    LLMRequest,
    LLMResponse,
    LLMUsage,
)


# ---------------------------------------------------------------------------
# Transport harness
# ---------------------------------------------------------------------------


def _request() -> httpx.Request:
    return httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions")


def _response(
    status_code: int = 200,
    *,
    json_body: object | None = None,
    content: bytes | None = None,
    headers: dict[str, str] | None = None,
    request: httpx.Request | None = None,
) -> httpx.Response:
    if content is None:
        if json_body is None:
            json_body = {
                "id": "g",
                "model": "m",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": ""},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {},
            }
        # BA-49 R2: a successful response requires honest accounting. Inject a
        # default valid usage/cost unless the caller supplies complete usage, so
        # tests that exercise other behavior stay valid. Tests that prove
        # rejection pass raw ``content=`` instead.
        if isinstance(json_body, dict):
            normalized = dict(json_body)
            usage = normalized.get("usage")
            required = {"prompt_tokens", "completion_tokens", "total_tokens"}
            if not isinstance(usage, dict) or not required <= set(usage):
                normalized["usage"] = {
                    "prompt_tokens": 1,
                    "completion_tokens": 1,
                    "total_tokens": 2,
                    "cost": 0.0,
                }
            else:
                usage = dict(usage)
                usage.setdefault("cost", 0.0)
                normalized["usage"] = usage
            # BA-49 R4: a successful response must establish the actual
            # downstream provider identity (the approved route).
            normalized.setdefault("provider", "openrouter")
            json_body = normalized
        content = json.dumps(json_body).encode("utf-8")
    return httpx.Response(
        status_code,
        content=content,
        headers={"content-type": "application/json", **(headers or {})},
        request=request or _request(),
    )


def _adapter(
    handler,
    *,
    enabled: bool = True,
    api_key: str = "sk-or-test-secret",
    model: str = "my-model",
    structured_output: bool = True,
    clock: SimulatedClock | None = None,
) -> OpenRouterAdapter:
    config = OpenRouterConfig(
        enabled=enabled,
        api_endpoint=DEFAULT_API_ENDPOINT,
        api_key=api_key,
        model=model,
        structured_output=structured_output,
        timeout_seconds=10.0,
        # BA-49 R2: enabling the adapter requires full live activation, and an
        # enabled transport cannot bypass it. Supply a complete synthetic gate
        # plus approved returned-model aliases used by these tests.
        max_completion_tokens=512,
        pricing_revision="PRICING_ADAPTER_TEST",
        tokenizer_revision="TOKENIZER_ADAPTER_TEST",
        privacy_approved=True,
        evaluation_authorized=True,
        routing_policy={"order": ["openrouter"], "allow_fallbacks": False},
        max_attempt_cost_usd=0.02,
        approved_returned_models=frozenset(
            {"m", "openai/gpt-4o", "openai/gpt-4o-2024-08-06"}
        ),
    )
    return OpenRouterAdapter(config, transport=handler, clock=clock)


# ---------------------------------------------------------------------------
# 1. Port conformance
# ---------------------------------------------------------------------------


def test_adapter_conforms_to_frozen_llm_provider_port() -> None:
    adapter = _adapter(lambda req: _response(200, json_body={"id": "g", "model": "m", "choices": [{"index": 0, "message": {"role": "assistant", "content": ""}, "finish_reason": "stop"}]}))
    from app.forge.providers.llm import LLMProvider

    assert isinstance(adapter, LLMProvider)
    assert adapter.provider_type == "llm"
    assert adapter.provider_name == "openrouter"
    assert callable(adapter.generate)
    assert callable(adapter.capabilities)
    assert callable(adapter.health)


def test_adapter_contract_is_versioned() -> None:
    assert OPENROUTER_PROVIDER_CONTRACT_V1 == "OPENROUTER_PROVIDER_CONTRACT_V1"


# ---------------------------------------------------------------------------
# 2. Disabled configuration
# ---------------------------------------------------------------------------


def test_disabled_adapter_fails_closed_before_any_call() -> None:
    adapter = _adapter(lambda req: _response(200, json_body={}), enabled=False)
    assert not adapter._config.is_configured()
    assert adapter.health().status == "unavailable"
    assert adapter.calls == 0
    with pytest.raises(ProviderConfigurationError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert adapter.calls == 1  # call was counted but never reached the provider


def test_disabled_adapter_health_is_unavailable_without_network() -> None:
    adapter = _adapter(lambda req: _response(200, json_body={}), enabled=False)
    health = adapter.health()
    assert health.status == "unavailable"
    assert "disabled" in health.detail.lower()


# ---------------------------------------------------------------------------
# 3. Missing secret
# ---------------------------------------------------------------------------


def test_missing_api_key_fails_closed() -> None:
    adapter = _adapter(lambda req: _response(200, json_body={}), api_key="")
    assert not adapter._config.is_configured()
    with pytest.raises(ProviderConfigurationError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)


def test_missing_model_fails_closed() -> None:
    adapter = _adapter(lambda req: _response(200, json_body={}), model="")
    assert not adapter._config.is_configured()
    with pytest.raises(ProviderConfigurationError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)


# ---------------------------------------------------------------------------
# 4. Explicit model selection
# ---------------------------------------------------------------------------


def test_explicit_model_is_sent_and_preserved() -> None:
    sent = {}

    def handler(req: httpx.Request) -> httpx.Response:
        sent["body"] = json.loads(req.content.decode("utf-8"))
        return _response(
            200,
            json_body={"id": "g", "model": "openai/gpt-4o", "choices": [
                {"index": 0, "message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}
            ], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}},
            request=req,
        )

    adapter = _adapter(handler, model="my-model")
    response = adapter.generate(LLMRequest(prompt="hi", model="my-model"), timeout_seconds=5.0)
    assert sent["body"]["model"] == "my-model"
    assert response.model == "openai/gpt-4o"  # provider-resolved identity preserved


# ---------------------------------------------------------------------------
# 5. Correct request construction
# ---------------------------------------------------------------------------


def test_request_uses_post_to_chat_completions_endpoint() -> None:
    captured: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["method"] = req.method
        captured["url"] = str(req.url)
        return _response(200, json_body={"id": "g", "model": "m", "choices": [{"index": 0, "message": {"role": "assistant", "content": ""}, "finish_reason": "stop"}]}, request=req)

    adapter = _adapter(handler)
    adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert captured["method"] == "POST"
    assert "chat/completions" in captured["url"]


def test_request_body_contains_prompt_model_and_messages() -> None:
    captured: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(req.content.decode("utf-8"))
        return _response(200, json_body={"id": "g", "model": "m", "choices": [{"index": 0, "message": {"role": "assistant", "content": ""}, "finish_reason": "stop"}]}, request=req)

    adapter = _adapter(handler)
    adapter.generate(
        LLMRequest(prompt="explain rekeying", model="my-model"), timeout_seconds=5.0
    )
    body = captured["body"]
    assert body["messages"] == [{"role": "user", "content": "explain rekeying"}]
    assert body["model"] == "my-model"


def test_max_completion_tokens_mapped_to_max_tokens() -> None:
    captured: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(req.content.decode("utf-8"))
        return _response(200, json_body={"id": "g", "model": "m", "choices": [{"index": 0, "message": {"role": "assistant", "content": ""}, "finish_reason": "stop"}]}, request=req)

    config = OpenRouterConfig(
        enabled=True, api_key="sk-or-test", model="my-model",
        max_completion_tokens=256,
        pricing_revision="PRICING_ADAPTER_TEST",
        tokenizer_revision="TOKENIZER_ADAPTER_TEST",
        privacy_approved=True,
        evaluation_authorized=True,
        routing_policy={"order": ["openrouter"], "allow_fallbacks": False},
        max_attempt_cost_usd=0.02,
        approved_returned_models=frozenset({"m", "my-model"}),
    )
    adapter = OpenRouterAdapter(config, transport=handler)
    adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert captured["body"]["max_tokens"] == 256


# ---------------------------------------------------------------------------
# 6. Authentication header handling
# ---------------------------------------------------------------------------


def test_authorization_header_is_bearer_and_secret_is_not_leaked() -> None:
    captured: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["headers"] = dict(req.headers)
        return _response(200, json_body={"id": "g", "model": "m", "choices": [{"index": 0, "message": {"role": "assistant", "content": ""}, "finish_reason": "stop"}]}, request=req)

    adapter = _adapter(handler, api_key="sk-or-SECRET_VALUE")
    adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    headers_lower = {k.lower(): v for k, v in captured["headers"].items()}
    assert headers_lower["authorization"] == "Bearer sk-or-SECRET_VALUE"
    # Secret never appears in safe diagnostic surfaces.
    assert "sk-or-SECRET_VALUE" not in str(adapter.health())


# ---------------------------------------------------------------------------
# 7. Structured schema request
# ---------------------------------------------------------------------------


def test_structured_output_sends_response_format_json_schema() -> None:
    captured: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(req.content.decode("utf-8"))
        return _response(
            200,
            json_body={"id": "g", "model": "m", "choices": [
                {"index": 0, "message": {"role": "assistant", "content": "{}"}, "finish_reason": "stop"}
            ]},
            request=req,
        )

    adapter = _adapter(handler)
    schema = {"type": "object", "required": ["sections"], "properties": {"sections": {"type": "array"}}}
    adapter.generate(
        LLMRequest(prompt="draft", response_schema=schema), timeout_seconds=5.0
    )
    rf = captured["body"]["response_format"]
    assert rf["type"] == "json_schema"
    assert rf["json_schema"]["name"] == "ask_cerebus_draft_v1"
    assert rf["json_schema"]["schema"] == schema
    assert rf["json_schema"]["strict"] is True


# ---------------------------------------------------------------------------
# 8. Unsupported capability
# ---------------------------------------------------------------------------


def test_structured_output_without_capability_refuses() -> None:
    adapter = _adapter(
        lambda req: _response(200, json_body={}),
        structured_output=False,
    )
    assert CAPABILITY_STRUCTURED_OUTPUT not in adapter.capabilities()
    with pytest.raises(ProviderInvalidRequestError):
        adapter.generate(
            LLMRequest(prompt="draft", response_schema={"type": "object", "required": ["a"]}),
            timeout_seconds=5.0,
        )
    assert adapter.calls == 1  # refused before transport, no retry


# ---------------------------------------------------------------------------
# 9. Valid response normalization
# ---------------------------------------------------------------------------


def test_valid_response_normalizes_to_llm_response() -> None:
    adapter = _adapter(
        lambda req: _response(
            200,
            json_body={
                "id": "gen-1",
                "model": "openai/gpt-4o",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "the answer"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 5, "completion_tokens": 7, "total_tokens": 12},
            },
            request=_request(),
        )
    )
    response = adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert isinstance(response, LLMResponse)
    assert response.text == "the answer"
    assert response.finish_reason == "stop"
    assert isinstance(response.usage, LLMUsage)


# ---------------------------------------------------------------------------
# 10. Actual model identity
# ---------------------------------------------------------------------------


def test_preserves_provider_resolved_model_identity() -> None:
    adapter = _adapter(
        lambda req: _response(
            200,
            json_body={"id": "g", "model": "openai/gpt-4o-2024-08-06", "choices": [
                {"index": 0, "message": {"role": "assistant", "content": "x"}, "finish_reason": "stop"}
            ], "usage": {}},
            request=_request(),
        ),
        model="openai/gpt-4o",  # alias requested
    )
    response = adapter.generate(LLMRequest(prompt="hi", model="openai/gpt-4o"), timeout_seconds=5.0)
    assert response.model == "openai/gpt-4o-2024-08-06"


# ---------------------------------------------------------------------------
# 11. Prompt/completion token accounting
# ---------------------------------------------------------------------------


def test_usage_is_taken_from_provider_report() -> None:
    adapter = _adapter(
        lambda req: _response(
            200,
            json_body={"id": "g", "model": "m", "choices": [
                {"index": 0, "message": {"role": "assistant", "content": "x"}, "finish_reason": "stop"}
            ], "usage": {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150}},
            request=_request(),
        )
    )
    response = adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert response.usage.prompt_tokens == 100
    assert response.usage.completion_tokens == 50
    assert response.usage.total_tokens == 150


# ---------------------------------------------------------------------------
# 12. Missing usage
# ---------------------------------------------------------------------------


def test_missing_usage_is_rejected_not_fabricated() -> None:
    # BA-49 R2: honest billing is mandatory. A response without usage is
    # rejected before a successful LLMResponse is constructed; it is never
    # fabricated as zero tokens or a negative sentinel cost.
    body = {
        "id": "g",
        "model": "m",
        "provider": "openrouter",
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": "x"}, "finish_reason": "stop"}
        ],
    }
    adapter = _adapter(
        lambda req: _response(
            200,
            content=json.dumps(body).encode("utf-8"),
            headers={"content-type": "application/json"},
            request=_request(),
        )
    )
    with pytest.raises(ProviderMalformedResponseError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)


# ---------------------------------------------------------------------------
# 13. Missing cost
# ---------------------------------------------------------------------------


def test_missing_cost_is_rejected_not_zeroed() -> None:
    # BA-49 R2: a missing provider cost is rejected, never collapsed to zero
    # (which would imply a free call) and never sent as a negative sentinel.
    body = {
        "id": "g",
        "model": "m",
        "provider": "openrouter",
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": "x"}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }
    adapter = _adapter(
        lambda req: _response(
            200,
            content=json.dumps(body).encode("utf-8"),
            headers={"content-type": "application/json"},
            request=_request(),
        )
    )
    with pytest.raises(ProviderMalformedResponseError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)


# ---------------------------------------------------------------------------
# 14. Malformed JSON
# ---------------------------------------------------------------------------


def test_malformed_json_body_is_refused() -> None:
    adapter = _adapter(
        lambda req: _response(
            200, content=b"not json at all",
            headers={"content-type": "application/json"}, request=_request(),
        )
    )
    with pytest.raises(ProviderMalformedResponseError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)


def test_non_json_content_type_is_refused() -> None:
    adapter = _adapter(
        lambda req: _response(
            200, content=b"<html>error</html>",
            headers={"content-type": "text/html"}, request=_request(),
        )
    )
    with pytest.raises(ProviderMalformedResponseError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)


# ---------------------------------------------------------------------------
# 15. Missing response content
# ---------------------------------------------------------------------------


def test_structured_output_with_missing_content_refuses_with_billing_established() -> None:
    """BA-50 R2 accounting independence: null content with valid billing
    establishes billing at zero and refuses the completion without an
    unknown-billing halt."""

    adapter = _adapter(
        lambda req: _response(
            200,
            json_body={"id": "g", "model": "m", "choices": [
                {"index": 0, "message": {}, "finish_reason": "stop"}
            ], "usage": {}},
            request=_request(),
        ),
        structured_output=True,
    )
    # No exception: billing is established, completion is refused.
    response = adapter.generate(
        LLMRequest(prompt="draft", response_schema={"type": "object", "required": ["a"]}),
        timeout_seconds=5.0,
    )
    assert response.text == ""
    assert response.structured is None
    assert response.finish_reason == "stop"
    assert response.usage.cost_usd == 0.0
    assert adapter.last_attempt_telemetry is not None
    assert adapter.last_attempt_telemetry.billing_established is True
    assert adapter.last_attempt_telemetry.reported_cost_usd == 0.0


# ---------------------------------------------------------------------------
# 16. Truncated completion
# ---------------------------------------------------------------------------


def test_truncated_completion_refuses_with_billing_established() -> None:
    """BA-50 R2 accounting independence: truncated finish reason with valid
    billing establishes billing at zero and refuses the completion without an
    unknown-billing halt."""

    adapter = _adapter(
        lambda req: _response(
            200,
            json_body={"id": "g", "model": "m", "choices": [
                {"index": 0, "message": {"role": "assistant", "content": "{\"sections\": ["}, "finish_reason": "length"}
            ], "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}},
            request=_request(),
        ),
        structured_output=True,
    )
    # No exception: billing is established, truncated completion is refused.
    response = adapter.generate(
        LLMRequest(prompt="draft", response_schema={"type": "object", "required": ["a"]}),
        timeout_seconds=5.0,
    )
    assert response.text == ""
    assert response.structured is None
    assert response.finish_reason == "length"
    assert response.usage.cost_usd == 0.0
    assert adapter.last_attempt_telemetry is not None
    assert adapter.last_attempt_telemetry.billing_established is True
    assert adapter.last_attempt_telemetry.reported_cost_usd == 0.0
    assert adapter.last_attempt_telemetry.finish_reason == "length"


# ---------------------------------------------------------------------------
# 17. Timeout normalization
# ---------------------------------------------------------------------------


def test_timeout_normalizes_to_provider_timeout_error() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timed out", request=req)

    adapter = _adapter(handler)
    with pytest.raises(ProviderTimeoutError) as excinfo:
        adapter.generate(LLMRequest(prompt="slow"), timeout_seconds=3.0)
    assert excinfo.value.failure_class == "timeout"
    assert excinfo.value.retryable is True


# ---------------------------------------------------------------------------
# 18. Rate-limit normalization
# ---------------------------------------------------------------------------


def test_rate_limit_normalizes_to_provider_rate_limited_error() -> None:
    adapter = _adapter(
        lambda req: _response(
            429,
            json_body={"error": {"message": "rate limited"}},
            headers={"retry-after": "2.5"},
            request=_request(),
        )
    )
    with pytest.raises(ProviderRateLimitedError) as excinfo:
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert excinfo.value.failure_class == "rate_limited"
    assert excinfo.value.retryable is True
    assert excinfo.value.retry_after_seconds == 2.5


# ---------------------------------------------------------------------------
# 19. Retry-After handling
# ---------------------------------------------------------------------------


def test_retry_after_is_preserved_when_supplied() -> None:
    adapter = _adapter(
        lambda req: _response(
            429, json_body={"error": {"message": "slow down"}},
            headers={"retry-after": "10"},
            request=_request(),
        )
    )
    with pytest.raises(ProviderRateLimitedError) as excinfo:
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert excinfo.value.retry_after_seconds == 10.0


def test_retry_after_absent_when_not_supplied() -> None:
    adapter = _adapter(
        lambda req: _response(429, json_body={"error": {"message": "slow down"}}, request=_request())
    )
    with pytest.raises(ProviderRateLimitedError) as excinfo:
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert excinfo.value.retry_after_seconds is None


# ---------------------------------------------------------------------------
# 20. Non-retryable authentication error
# ---------------------------------------------------------------------------


def test_authentication_failed_is_non_retryable() -> None:
    adapter = _adapter(
        lambda req: _response(401, json_body={"error": {"message": "bad key"}}, request=_request())
    )
    with pytest.raises(ProviderAuthenticationFailedError) as excinfo:
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert excinfo.value.failure_class == "authentication_failed"
    assert excinfo.value.retryable is False


# ---------------------------------------------------------------------------
# 21. Provider unavailable
# ---------------------------------------------------------------------------


def test_server_error_normalizes_to_unavailable() -> None:
    adapter = _adapter(
        lambda req: _response(502, json_body={"error": {"message": "bad gateway"}}, request=_request())
    )
    with pytest.raises(ProviderUnavailableError) as excinfo:
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert excinfo.value.failure_class == "unavailable"
    assert excinfo.value.retryable is True


# ---------------------------------------------------------------------------
# 22. Cancellation before transport
# ---------------------------------------------------------------------------


def test_cancellation_before_transport_raises_cancelled() -> None:
    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _response(200, json_body={"id": "g", "model": "m", "choices": [{"index": 0, "message": {"role": "assistant", "content": ""}, "finish_reason": "stop"}]}, request=req)

    adapter = _adapter(handler)
    with pytest.raises(ProviderCancelledError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0, cancel=lambda: True)
    assert calls == 0  # transport never reached


# ---------------------------------------------------------------------------
# 23. Actual supported cancellation behavior
# ---------------------------------------------------------------------------


def test_cannot_interrupt_in_flight_sync_request_bounded_by_timeout() -> None:
    """Sync httpx cannot be interrupted mid-flight; cancellation is pre-call
    and the attempt is bounded by the configured timeout."""
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("connect timed out", request=req)

    adapter = _adapter(handler)
    cancelled = {"value": False}
    with pytest.raises(ProviderTimeoutError):
        adapter.generate(
            LLMRequest(prompt="hi"), timeout_seconds=2.0, cancel=lambda: cancelled["value"]
        )
    # The timeout error surfaces (bounded), not a partial success.
    assert adapter.calls == 1


# ---------------------------------------------------------------------------
# 24. Pure health inspection
# ---------------------------------------------------------------------------


def test_health_is_pure_and_side_effect_free() -> None:
    adapter = _adapter(
        lambda req: _response(200, json_body={}),
        enabled=True, api_key="sk-or-test", model="my-model",
    )
    before = adapter.calls
    health = adapter.health()
    assert adapter.calls == before  # no generate call
    assert health.status == "healthy"
    assert health.provider_type == "llm"
    assert health.provider_name == "openrouter"
    # The detail honestly reports that no network was probed (pure health).


def test_health_unavailable_when_misconfigured_without_network() -> None:
    adapter = _adapter(lambda req: _response(200, json_body={}), enabled=True, api_key="", model="")
    assert adapter.health().status == "unavailable"
    assert adapter.calls == 0


# ---------------------------------------------------------------------------
# 25. No network during import
# ---------------------------------------------------------------------------


def test_module_import_performs_no_network(monkeypatch) -> None:
    original = socket.socket

    def denied(*args, **kwargs):
        raise AssertionError("network socket opened during import")

    # The adapter module imports only stdlib and httpx at module level;
    # neither opens a socket on import. Guard import-time behaviour anyway.
    monkeypatch.setattr(socket, "socket", denied)
    try:
        import app.forge.adapters.openrouter as module
    finally:
        monkeypatch.setattr(socket, "socket", original)
    assert module.OPENROUTER_PROVIDER_CONTRACT_V1 == "OPENROUTER_PROVIDER_CONTRACT_V1"


def test_construction_performs_no_network() -> None:
    # Constructing with the real (uninjected) client opens no connection until
    # send() is called.
    config = OpenRouterConfig(enabled=True, api_key="sk-or-test", model="my-model")
    adapter = OpenRouterAdapter(config)  # transport=None -> real client
    assert adapter.calls == 0
    assert adapter.last_request is None


# ---------------------------------------------------------------------------
# 26. No secret leakage
# ---------------------------------------------------------------------------


def test_no_secret_in_exception_details_or_redacted_summary() -> None:
    adapter = _adapter(
        lambda req: _response(401, json_body={"error": {"message": "bad key"}}, request=_request())
    )
    with pytest.raises(ProviderAuthenticationFailedError) as excinfo:
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    error_text = str(excinfo.value)
    summary = json.dumps(excinfo.value.redacted_summary(), default=str)
    assert "sk-or-test-secret" not in error_text
    assert "sk-or-test-secret" not in summary
    assert "Authorization" not in summary
    assert excinfo.value.redacted_summary()["failure_class"] == "authentication_failed"


def test_request_contains_no_secret_in_loggable_places() -> None:
    captured: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["url"] = str(req.url)
        return _response(200, json_body={"id": "g", "model": "m", "choices": [{"index": 0, "message": {"role": "assistant", "content": ""}, "finish_reason": "stop"}]}, request=req)

    adapter = _adapter(handler, api_key="sk-or-h1dd3n")
    adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    # The URL carries no key; the key lives only in the Authorization header.
    assert "sk-or-h1dd3n" not in captured["url"]


# ---------------------------------------------------------------------------
# 27. No hidden adapter retries
# ---------------------------------------------------------------------------


def test_no_hidden_adapter_retries_on_failure() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=req)

    adapter = _adapter(handler)
    with pytest.raises(ProviderUnavailableError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert adapter.calls == 1  # exactly one attempt, never retried


def test_transport_is_called_once_per_generate() -> None:
    calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return _response(200, json_body={"id": "g", "model": "m", "choices": [{"index": 0, "message": {"role": "assistant", "content": ""}, "finish_reason": "stop"}]}, request=req)

    adapter = _adapter(handler)
    adapter.generate(LLMRequest(prompt="one"), timeout_seconds=5.0)
    adapter.generate(LLMRequest(prompt="two"), timeout_seconds=5.0)
    assert calls == 2
    assert adapter.calls == 2


# ---------------------------------------------------------------------------
# Environment-based configuration (no secrets committed)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 28. BA-50 zero-price route and reasoning-effort passthrough
# ---------------------------------------------------------------------------


def test_reserve_usd_allows_zero_for_verified_free_pricing() -> None:
    schedule = AttemptPricing(
        revision="PRICING_FREE_OBSERVED",
        input_usd_per_1k=0,
        output_usd_per_1k=0,
        model="free-model-1",
        provider="nvidia",
    )
    assert schedule.reserve_usd(8192, 2048) == 0.0


def test_reserve_usd_still_rejects_negative() -> None:
    schedule = AttemptPricing(
        revision="PRICING_FREE_OBSERVED",
        input_usd_per_1k=0,
        output_usd_per_1k=0,
        model="free-model-1",
        provider="nvidia",
    )
    with pytest.raises(ValueError):
        schedule.reserve_usd(-1, 1)


def test_zero_internal_allowance_is_honest_only_for_zero_price_route() -> None:
    free_config = OpenRouterConfig(
        enabled=True,
        api_key="sk-or-test",
        model="free-model-1",
        max_completion_tokens=256,
        pricing_revision="PRICING_FREE_OBSERVED",
        tokenizer_revision="TOKENIZER_TEST",
        privacy_approved=True,
        evaluation_authorized=True,
        routing_policy={"order": ["nvidia"], "allow_fallbacks": False},
        max_attempt_cost_usd=0,
        approved_returned_models=frozenset({"free-model-1"}),
        pricing=AttemptPricing(
            revision="PRICING_FREE_OBSERVED",
            input_usd_per_1k=0,
            output_usd_per_1k=0,
            model="free-model-1",
            provider="nvidia",
        ),
        reasoning_effort=None,
    )
    assert missing_live_activation_requirements(free_config) == ()

    priced_config = replace(
        free_config,
        pricing_revision="PRICING_PAID_OBSERVED",
        pricing=AttemptPricing(
            revision="PRICING_PAID_OBSERVED",
            input_usd_per_1k=0.001,
            output_usd_per_1k=0.02,
            model="free-model-1",
            provider="nvidia",
        ),
    )
    assert "max_attempt_cost_usd" in missing_live_activation_requirements(priced_config)

    unpriced_free_config = replace(free_config, pricing=None)
    assert "max_attempt_cost_usd" in missing_live_activation_requirements(
        unpriced_free_config
    )


def test_reasoning_effort_is_passed_through_only_when_configured() -> None:
    captured: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(req.content.decode("utf-8"))
        return _response(
            200,
            json_body={"id": "g", "model": "free-model-1", "choices": [
                {"index": 0, "message": {"role": "assistant", "content": "{}"}, "finish_reason": "stop"}
            ]},
            request=req,
        )

    config = OpenRouterConfig(
        enabled=True,
        api_key="sk-or-test",
        model="free-model-1",
        max_completion_tokens=256,
        pricing_revision="PRICING_FREE_OBSERVED",
        tokenizer_revision="TOKENIZER_TEST",
        privacy_approved=True,
        evaluation_authorized=True,
        routing_policy={"order": ["openrouter"], "allow_fallbacks": False},
        max_attempt_cost_usd=0,
        approved_returned_models=frozenset({"free-model-1"}),
        pricing=AttemptPricing(
            revision="PRICING_FREE_OBSERVED",
            input_usd_per_1k=0,
            output_usd_per_1k=0,
            model="free-model-1",
            provider="openrouter",
        ),
        reasoning_effort="low",
    )
    adapter = OpenRouterAdapter(config, transport=handler)
    adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert captured["body"].get("reasoning") == {"effort": "low"}

    default_captured: dict[str, object] = {}

    def default_handler(req: httpx.Request) -> httpx.Response:
        default_captured["body"] = json.loads(req.content.decode("utf-8"))
        return _response(200, json_body={"id": "g", "model": "free-model-1", "choices": [
            {"index": 0, "message": {"role": "assistant", "content": "{}"}, "finish_reason": "stop"}
        ]}, request=req)

    default_config = replace(config, reasoning_effort=None)
    default_adapter = OpenRouterAdapter(default_config, transport=default_handler)
    default_adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert "reasoning" not in default_captured["body"]
    assert default_captured["body"]["model"] == "free-model-1"


def test_config_from_environment_defaults_disabled(monkeypatch) -> None:
    for name in (
        "FORGE_OPENROUTER_ENABLED", "FORGE_OPENROUTER_API_KEY", "FORGE_OPENROUTER_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)
    config = openrouter_config_from_environment()
    assert config.enabled is False
    assert config.api_key == ""
    assert config.model == ""
    assert not config.is_configured()


def test_config_from_environment_reads_values(monkeypatch) -> None:
    monkeypatch.setenv("FORGE_OPENROUTER_ENABLED", "true")
    monkeypatch.setenv("FORGE_OPENROUTER_API_KEY", "sk-or-env-key")
    monkeypatch.setenv("FORGE_OPENROUTER_MODEL", "env-model-1")
    monkeypatch.setenv("FORGE_OPENROUTER_STRUCTURED_OUTPUT", "true")
    monkeypatch.setenv("FORGE_OPENROUTER_TIMEOUT_SECONDS", "7")
    config = openrouter_config_from_environment()
    assert config.enabled is True
    assert config.api_key == "sk-or-env-key"
    assert config.model == "env-model-1"
    assert config.structured_output is True
    assert config.timeout_seconds == 7.0
    assert config.is_configured()


def test_build_openrouter_adapter_returns_adapter() -> None:
    config = OpenRouterConfig(
        enabled=True, api_key="sk-or-test", model="m", structured_output=True
    )
    adapter = build_openrouter_adapter(config)
    assert isinstance(adapter, OpenRouterAdapter)
    assert adapter.capabilities() == frozenset({CAPABILITY_STRUCTURED_OUTPUT})


# All frozen failure classes are represented in normalization mapping.
def test_normalization_covers_frozen_failure_classes() -> None:
    assert "timeout" in FAILURE_CLASSES
    assert "rate_limited" in FAILURE_CLASSES
    assert "unavailable" in FAILURE_CLASSES
    assert "authentication_failed" in FAILURE_CLASSES
    assert "malformed_response" in FAILURE_CLASSES
    assert "unknown" in FAILURE_CLASSES


# ---------------------------------------------------------------------------
# BA-50 R2 accounting independence
#
# Billing validity and answer validity are independent. A malformed or
# refused completion must not invalidate otherwise independently established
# billing evidence.
# ---------------------------------------------------------------------------


def _accounting_response(
    *,
    content: str | None = "{}",
    finish_reason: str = "stop",
    usage: dict[str, object] | None = None,
    model: str = "free-model-1",
    provider: str = "nvidia",
) -> dict[str, object]:
    body: dict[str, object] = {
        "id": "gen-acct",
        "model": model,
        "provider": provider,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": finish_reason,
            }
        ],
    }
    if usage is not None:
        body["usage"] = usage
    return body


def test_valid_content_and_valid_billing_establishes_billing() -> None:
    """Valid content + valid billing: success, billing settled."""

    def handler(req: httpx.Request) -> httpx.Response:
        return _response(
            200,
            json_body=_accounting_response(
                content='{"sections": []}',
                usage={
                    "prompt_tokens": 10,
                    "completion_tokens": 20,
                    "total_tokens": 30,
                    "cost": 0.0,
                },
            ),
            request=req,
        )

    config = OpenRouterConfig(
        enabled=True,
        api_key="sk-or-test",
        model="free-model-1",
        max_completion_tokens=256,
        structured_output=True,
        pricing_revision="PRICING_FREE_OBSERVED",
        tokenizer_revision="TOKENIZER_TEST",
        privacy_approved=True,
        evaluation_authorized=True,
        routing_policy={"order": ["nvidia"], "allow_fallbacks": False},
        max_attempt_cost_usd=0,
        approved_returned_models=frozenset({"free-model-1"}),
        pricing=AttemptPricing(
            revision="PRICING_FREE_OBSERVED",
            input_usd_per_1k=0,
            output_usd_per_1k=0,
            model="free-model-1",
            provider="nvidia",
        ),
    )
    adapter = OpenRouterAdapter(config, transport=handler)
    response = adapter.generate(
        LLMRequest(prompt="hi", response_schema={"type": "object"}),
        timeout_seconds=5.0,
    )
    assert response.text == '{"sections": []}'
    assert response.structured == {"sections": []}
    assert response.finish_reason == "stop"
    assert response.usage.cost_usd == 0.0
    assert adapter.last_attempt_telemetry is not None
    assert adapter.last_attempt_telemetry.billing_established is True


def test_null_content_and_valid_billing_refuses_completion() -> None:
    """Null content + valid billing: billing settled, completion refused."""

    def handler(req: httpx.Request) -> httpx.Response:
        return _response(
            200,
            json_body=_accounting_response(
                content=None,
                usage={
                    "prompt_tokens": 10,
                    "completion_tokens": 20,
                    "total_tokens": 30,
                    "cost": 0.0,
                },
            ),
            request=req,
        )

    config = OpenRouterConfig(
        enabled=True,
        api_key="sk-or-test",
        model="free-model-1",
        max_completion_tokens=256,
        structured_output=True,
        pricing_revision="PRICING_FREE_OBSERVED",
        tokenizer_revision="TOKENIZER_TEST",
        privacy_approved=True,
        evaluation_authorized=True,
        routing_policy={"order": ["nvidia"], "allow_fallbacks": False},
        max_attempt_cost_usd=0,
        approved_returned_models=frozenset({"free-model-1"}),
        pricing=AttemptPricing(
            revision="PRICING_FREE_OBSERVED",
            input_usd_per_1k=0,
            output_usd_per_1k=0,
            model="free-model-1",
            provider="nvidia",
        ),
    )
    adapter = OpenRouterAdapter(config, transport=handler)
    response = adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert response.text == ""
    assert response.structured is None
    assert response.finish_reason == "stop"
    assert response.usage.cost_usd == 0.0
    assert adapter.last_attempt_telemetry is not None
    assert adapter.last_attempt_telemetry.billing_established is True
    assert adapter.last_attempt_telemetry.reported_cost_usd == 0.0


def test_invalid_json_content_and_valid_billing_refuses_draft() -> None:
    """Invalid JSON content + valid billing: billing settled, draft refused."""

    def handler(req: httpx.Request) -> httpx.Response:
        return _response(
            200,
            json_body=_accounting_response(
                content="{not json",
                usage={
                    "prompt_tokens": 10,
                    "completion_tokens": 20,
                    "total_tokens": 30,
                    "cost": 0.0,
                },
            ),
            request=req,
        )

    config = OpenRouterConfig(
        enabled=True,
        api_key="sk-or-test",
        model="free-model-1",
        max_completion_tokens=256,
        structured_output=True,
        pricing_revision="PRICING_FREE_OBSERVED",
        tokenizer_revision="TOKENIZER_TEST",
        privacy_approved=True,
        evaluation_authorized=True,
        routing_policy={"order": ["nvidia"], "allow_fallbacks": False},
        max_attempt_cost_usd=0,
        approved_returned_models=frozenset({"free-model-1"}),
        pricing=AttemptPricing(
            revision="PRICING_FREE_OBSERVED",
            input_usd_per_1k=0,
            output_usd_per_1k=0,
            model="free-model-1",
            provider="nvidia",
        ),
    )
    adapter = OpenRouterAdapter(config, transport=handler)
    response = adapter.generate(
        LLMRequest(prompt="draft", response_schema={"type": "object"}),
        timeout_seconds=5.0,
    )
    assert response.text == "{not json"
    assert response.structured is None
    assert response.finish_reason == "stop"
    assert response.usage.cost_usd == 0.0
    assert adapter.last_attempt_telemetry is not None
    assert adapter.last_attempt_telemetry.billing_established is True


def test_missing_content_and_missing_billing_is_unknown_billing() -> None:
    """Missing content + missing billing: unknown billing, ledger halts."""

    def handler(req: httpx.Request) -> httpx.Response:
        return _response(
            200,
            content=json.dumps(_accounting_response(content=None, usage=None)),
            headers={"content-type": "application/json"},
            request=req,
        )

    config = OpenRouterConfig(
        enabled=True,
        api_key="sk-or-test",
        model="free-model-1",
        max_completion_tokens=256,
        structured_output=True,
        pricing_revision="PRICING_FREE_OBSERVED",
        tokenizer_revision="TOKENIZER_TEST",
        privacy_approved=True,
        evaluation_authorized=True,
        routing_policy={"order": ["nvidia"], "allow_fallbacks": False},
        max_attempt_cost_usd=0,
        approved_returned_models=frozenset({"free-model-1"}),
        pricing=AttemptPricing(
            revision="PRICING_FREE_OBSERVED",
            input_usd_per_1k=0,
            output_usd_per_1k=0,
            model="free-model-1",
            provider="nvidia",
        ),
    )
    adapter = OpenRouterAdapter(config, transport=handler)
    with pytest.raises(UnknownBillingExposure):
        adapter.generate(LLMRequest(prompt="draft", response_schema={"type": "object"}),
                       timeout_seconds=5.0)
    # Billing could not be established, so no LLMResponse is constructed.
    assert adapter.last_attempt_telemetry is not None
    assert adapter.last_attempt_telemetry.rejection_stage == "parse"


def test_unexpected_nonzero_cost_on_free_route_halts_ledger() -> None:
    """Nonzero reported cost on a verified free route: the ledger halts on
    reserve overrun. A nonzero charge is never rounded to zero."""

    ledger = SpendingLedger(max_total_usd=5.0, max_attempts=5)

    def handler(req: httpx.Request) -> httpx.Response:
        return _response(
            200,
            json_body=_accounting_response(
                content='{"sections": []}',
                usage={
                    "prompt_tokens": 10,
                    "completion_tokens": 20,
                    "total_tokens": 30,
                    "cost": 0.0001,  # nonzero charge on a free route
                },
            ),
            request=req,
        )

    config = OpenRouterConfig(
        enabled=True,
        api_key="sk-or-test",
        model="free-model-1",
        max_completion_tokens=256,
        structured_output=True,
        pricing_revision="PRICING_FREE_OBSERVED",
        tokenizer_revision="TOKENIZER_TEST",
        privacy_approved=True,
        evaluation_authorized=True,
        routing_policy={"order": ["nvidia"], "allow_fallbacks": False},
        max_attempt_cost_usd=0,
        approved_returned_models=frozenset({"free-model-1"}),
        pricing=AttemptPricing(
            revision="PRICING_FREE_OBSERVED",
            input_usd_per_1k=0,
            output_usd_per_1k=0,
            model="free-model-1",
            provider="nvidia",
        ),
    )
    adapter = OpenRouterAdapter(config, transport=handler, ledger=ledger)
    # The response parses successfully (nonzero cost is valid accounting),
    # but settle_success halts the ledger because actual cost exceeds the
    # zero reserve. No exception propagates from generate; the halt is on
    # the ledger.
    response = adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert response.usage.cost_usd == 0.0001
    assert ledger.halted is True
    assert "prohibited positive charge on a zero-cost route" in ledger.halt_reason
    assert adapter.last_attempt_telemetry is not None
    assert adapter.last_attempt_telemetry.billing_established is True
    assert adapter.last_attempt_telemetry.reported_cost_usd == 0.0001

def test_small_positive_charge_below_tolerance_triggers_prohibition() -> None:
    """Even a tiny positive charge below rounding/tolerance on a zero-cost route
    triggers the zero-expenditure prohibition and no answer is published.

    settle_success tolerates overrun only up to 1e-9 for non-zero routes; a
    zero-cost route must prohibit ANY positive charge regardless of size.
    """
    ledger = SpendingLedger(max_total_usd=5.0, max_attempts=5)

    def handler(req: httpx.Request) -> httpx.Response:
        return _response(
            200,
            json_body=_accounting_response(
                content='{"sections": []}',
                usage={
                    "prompt_tokens": 10,
                    "completion_tokens": 20,
                    "total_tokens": 30,
                    "cost": 0.0000000004,  # 4e-10 USD, below the 1e-9 tolerance
                },
            ),
            request=req,
        )

    config = OpenRouterConfig(
        enabled=True,
        api_key="sk-or-test",
        model="free-model-1",
        max_completion_tokens=256,
        structured_output=True,
        pricing_revision="PRICING_FREE_OBSERVED",
        tokenizer_revision="TOKENIZER_TEST",
        privacy_approved=True,
        evaluation_authorized=True,
        routing_policy={"order": ["nvidia"], "allow_fallbacks": False},
        max_attempt_cost_usd=0,
        approved_returned_models=frozenset({"free-model-1"}),
        pricing=AttemptPricing(
            revision="PRICING_FREE_OBSERVED",
            input_usd_per_1k=0,
            output_usd_per_1k=0,
            model="free-model-1",
            provider="nvidia",
        ),
    )
    adapter = OpenRouterAdapter(config, transport=handler, ledger=ledger)

    response = adapter.generate(
        LLMRequest(prompt="hi", response_schema={"type": "object"}),
        timeout_seconds=5.0,
    )

    # Billing is established and the charge is recorded honestly,
    # but no successful answer is published: structured is refused.
    # The frozen LLMUsage contract keeps cost_usd rounded to 8 decimals
    # (-> 0.0). The raw reported charge is retained by the adapter and by
    # telemetry, so a sub-tolerance positive charge stays distinguishable
    # from an observed zero without extending the frozen port.
    assert response.structured is None
    assert response.text == ""
    assert response.usage.cost_usd == 0.0
    assert ledger.halted is True
    assert "prohibited positive charge on a zero-cost route" in ledger.halt_reason
    assert adapter.last_attempt_telemetry is not None
    assert adapter.last_attempt_telemetry.billing_established is True
    assert adapter.last_attempt_telemetry.reported_cost_usd == 0.0000000004


def test_small_positive_charge_above_tolerance_triggers_prohibition() -> None:
    """A positive charge above tolerance on a zero-cost route also halts
    and publishes no answer."""
    ledger = SpendingLedger(max_total_usd=5.0, max_attempts=5)

    def handler(req: httpx.Request) -> httpx.Response:
        return _response(
            200,
            json_body=_accounting_response(
                content='{"sections": []}',
                usage={
                    "prompt_tokens": 10,
                    "completion_tokens": 20,
                    "total_tokens": 30,
                    "cost": 0.0001,
                },
            ),
            request=req,
        )

    config = OpenRouterConfig(
        enabled=True,
        api_key="sk-or-test",
        model="free-model-1",
        max_completion_tokens=256,
        structured_output=True,
        pricing_revision="PRICING_FREE_OBSERVED",
        tokenizer_revision="TOKENIZER_TEST",
        privacy_approved=True,
        evaluation_authorized=True,
        routing_policy={"order": ["nvidia"], "allow_fallbacks": False},
        max_attempt_cost_usd=0,
        approved_returned_models=frozenset({"free-model-1"}),
        pricing=AttemptPricing(
            revision="PRICING_FREE_OBSERVED",
            input_usd_per_1k=0,
            output_usd_per_1k=0,
            model="free-model-1",
            provider="nvidia",
        ),
    )
    adapter = OpenRouterAdapter(config, transport=handler, ledger=ledger)

    response = adapter.generate(
        LLMRequest(prompt="hi", response_schema={"type": "object"}),
        timeout_seconds=5.0,
    )
    assert response.structured is None
    assert response.text == ""
    assert ledger.halted is True


def test_observed_zero_does_not_trigger_prohibition() -> None:
    """A genuine reported zero on a zero-cost route is accepted and published.

    Distinguishes an observed zero from an unavailable/missing measurement.
    """
    ledger = SpendingLedger(max_total_usd=5.0, max_attempts=5)

    def handler(req: httpx.Request) -> httpx.Response:
        return _response(
            200,
            json_body=_accounting_response(
                content='{"sections": []}',
                usage={
                    "prompt_tokens": 10,
                    "completion_tokens": 20,
                    "total_tokens": 30,
                    "cost": 0.0,
                },
            ),
            request=req,
        )

    config = OpenRouterConfig(
        enabled=True,
        api_key="sk-or-test",
        model="free-model-1",
        max_completion_tokens=256,
        structured_output=True,
        pricing_revision="PRICING_FREE_OBSERVED",
        tokenizer_revision="TOKENIZER_TEST",
        privacy_approved=True,
        evaluation_authorized=True,
        routing_policy={"order": ["nvidia"], "allow_fallbacks": False},
        max_attempt_cost_usd=0,
        approved_returned_models=frozenset({"free-model-1"}),
        pricing=AttemptPricing(
            revision="PRICING_FREE_OBSERVED",
            input_usd_per_1k=0,
            output_usd_per_1k=0,
            model="free-model-1",
            provider="nvidia",
        ),
    )
    adapter = OpenRouterAdapter(config, transport=handler, ledger=ledger)

    response = adapter.generate(
        LLMRequest(prompt="hi", response_schema={"type": "object"}),
        timeout_seconds=5.0,
    )
    assert response.structured == {"sections": []}
    assert response.text == '{"sections": []}'
    assert response.usage.cost_usd == 0.0
    assert ledger.halted is False

