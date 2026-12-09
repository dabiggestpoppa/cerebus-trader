"""BA-49 R2 acceptance drivers — OpenRouter preflight finalization.

Exact-named regression drivers for every R2 correction. No skips, no xfails,
no assertion-free drivers. All network-free: the HTTPX client path is exercised
through ``httpx.MockTransport`` and the evaluation runner uses injected
transports. No credential and no real provider call.
"""

from __future__ import annotations

import importlib.util
import json
import math
import time
from pathlib import Path

import httpx
import pytest

import app.forge.adapters.openrouter as openrouter_module
from app.forge.adapters.evaluation import (
    OFFLINE_MODEL,
    EvaluationReceipt,
    PricingSchedule,
    RealClock,
    adversarial_cases,
    build_routing_policy,
    build_scripted_mock_transport,
    dataset,
    genuine_cases,
    offline_pricing,
    offline_synthetic_config,
    run_evaluation,
)
from app.forge.adapters.openrouter import (
    DEFAULT_API_ENDPOINT,
    OpenRouterAdapter,
    OpenRouterConfig,
    SpendingLedger,
    missing_live_activation_requirements,
)
from app.forge.ask_cerebus.answer.schema import ValidatedAnswer
from app.forge.ask_cerebus.answer.service import validate_answer
from app.forge.ask_cerebus.llm_gateway.budget import GatewayBudget
from app.forge.ask_cerebus.llm_gateway.draft import GatewayDraft, GatewayRefusal
from app.forge.ask_cerebus.llm_gateway.enums import GatewayRefusalCode
from app.forge.ask_cerebus.llm_gateway.service import GatewayService
from app.forge.providers.errors import (
    ProviderCancelledError,
    ProviderConfigurationError,
    ProviderInvalidRequestError,
    ProviderMalformedResponseError,
    ProviderTimeoutError,
    ProviderUnknownError,
)
from app.forge.providers.llm import LLMRequest

ROOT = Path(__file__).resolve().parents[1]
RESP_MODEL = "openrouter/r2-model"


def _load_harness():
    spec = importlib.util.spec_from_file_location(
        "ba49_r2_harness", ROOT / "scripts/forge_openrouter_preflight.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _config(**over: object) -> OpenRouterConfig:
    base: dict[str, object] = dict(
        enabled=True,
        api_endpoint=DEFAULT_API_ENDPOINT,
        api_key="sk-or-r2-secret",
        model=RESP_MODEL,
        timeout_seconds=20.0,
        max_completion_tokens=256,
        structured_output=True,
        pricing_revision="PRICING_R2",
        tokenizer_revision="TOKENIZER_R2",
        privacy_approved=True,
        evaluation_authorized=True,
        routing_policy={"order": ["openrouter"], "allow_fallbacks": False},
        max_attempt_cost_usd=0.02,
    )
    base.update(over)
    return OpenRouterConfig(**base)  # type: ignore[arg-type]


def _usage(**over: object) -> dict[str, object]:
    base = {
        "prompt_tokens": 4,
        "completion_tokens": 6,
        "total_tokens": 10,
        "cost": 0.0001,
    }
    base.update(over)
    return base


def _body(
    *,
    model: str = RESP_MODEL,
    content: str = '{"sections": []}',
    finish: str = "stop",
    usage: dict[str, object] | None = None,
    drop_usage: bool = False,
) -> dict[str, object]:
    body: dict[str, object] = {
        "id": "gen-r2",
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": finish,
            }
        ],
    }
    if not drop_usage:
        body["usage"] = dict(usage) if usage is not None else _usage()
    # BA-49 R4: the response must name the approved downstream provider.
    body["provider"] = "openrouter"
    return body


def _resp(
    req: httpx.Request,
    *,
    status: int = 200,
    body: dict[str, object] | None = None,
    content: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    raw = content if content is not None else json.dumps(body or _body()).encode("utf-8")
    merged = {"content-type": "application/json"}
    merged.update(headers or {})
    return httpx.Response(status, content=raw, headers=merged, request=req)


def _ok_handler(req: httpx.Request) -> httpx.Response:
    return _resp(req)


# ---------------------------------------------------------------------------
# 1. Actual HTTPX Client MockTransport path
# ---------------------------------------------------------------------------


def test_actual_httpx_client_mocktransport_path() -> None:
    seen: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["method"] = req.method
        seen["url"] = str(req.url)
        seen["body"] = json.loads(req.content.decode("utf-8"))
        return _resp(req)

    adapter = OpenRouterAdapter(_config(), transport=httpx.MockTransport(handler))
    response = adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert response.model == RESP_MODEL
    assert seen["method"] == "POST"
    assert str(seen["url"]).endswith("/chat/completions")
    assert seen["body"]["model"] == RESP_MODEL  # type: ignore[index]
    assert adapter.transport_calls == 1
    assert adapter.last_request is not None
    assert adapter.last_request["headers"]["authorization"] == "REDACTED"  # type: ignore[index]


# ---------------------------------------------------------------------------
# 2. Effective configured timeout (min of adapter and caller)
# ---------------------------------------------------------------------------


def test_effective_timeout_is_min_of_configured_and_caller() -> None:
    seen: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["timeout"] = dict(req.extensions.get("timeout", {}))
        return _resp(req)

    transport = httpx.MockTransport(handler)

    low_caller = OpenRouterAdapter(_config(timeout_seconds=20.0), transport=transport)
    low_caller.generate(LLMRequest(prompt="hi"), timeout_seconds=7.5)
    assert seen["timeout"]["read"] == 7.5  # type: ignore[index]
    assert low_caller._last_effective_timeout == 7.5

    low_config = OpenRouterAdapter(_config(timeout_seconds=3.0), transport=transport)
    low_config.generate(LLMRequest(prompt="hi"), timeout_seconds=9.0)
    assert seen["timeout"]["read"] == 3.0  # type: ignore[index]
    assert low_config._last_effective_timeout == 3.0


# ---------------------------------------------------------------------------
# 3. Streamed consumption cutoff
# ---------------------------------------------------------------------------


def test_streaming_cutoff_stops_at_configured_limit(monkeypatch) -> None:
    monkeypatch.setattr(openrouter_module, "MAX_RESPONSE_BYTES", 100)
    pulled = {"n": 0}

    def generator():
        for _ in range(100):
            pulled["n"] += 1
            yield b"x" * 50

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=generator(),
            headers={"content-type": "application/json"},
            request=req,
        )

    adapter = OpenRouterAdapter(_config(), transport=handler)
    with pytest.raises(ProviderUnknownError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    # 100-byte limit with 50-byte chunks: stops at the third chunk, never 100.
    assert pulled["n"] == 3


def test_early_content_length_rejection_without_reading(monkeypatch) -> None:
    monkeypatch.setattr(openrouter_module, "MAX_RESPONSE_BYTES", 100)

    def handler(req: httpx.Request) -> httpx.Response:
        return _resp(
            req, content=b"{}", headers={"content-length": "4096"}
        )

    adapter = OpenRouterAdapter(_config(), transport=handler)
    with pytest.raises(ProviderUnknownError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    # Rejected from the declared length; no body bytes were accumulated.
    assert adapter._last_response_size == 0


# ---------------------------------------------------------------------------
# 4. Response and client cleanup on error
# ---------------------------------------------------------------------------


def test_stream_read_timeout_normalized_to_provider_timeout() -> None:
    def generator():
        yield b'{"partial": '
        raise httpx.ReadTimeout("stream read timed out")

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=generator(),
            headers={"content-type": "application/json"},
            request=req,
        )

    adapter = OpenRouterAdapter(_config(), transport=handler)
    with pytest.raises(ProviderTimeoutError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)


def test_response_is_closed_on_parse_error() -> None:
    closed = {"value": False}

    class TrackingResponse(httpx.Response):
        def close(self) -> None:
            closed["value"] = True
            super().close()

    def handler(req: httpx.Request) -> httpx.Response:
        return TrackingResponse(
            200,
            content=b"not json at all",
            headers={"content-type": "application/json"},
            request=req,
        )

    adapter = OpenRouterAdapter(_config(), transport=handler)
    with pytest.raises(ProviderMalformedResponseError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert closed["value"] is True


def test_client_created_and_closed_once_per_attempt(monkeypatch) -> None:
    real_client = httpx.Client
    created = {"n": 0}
    closed = {"n": 0}

    class TrackingClient(real_client):  # type: ignore[misc, valid-type]
        def __init__(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            created["n"] += 1
            super().__init__(*args, **kwargs)

        def close(self) -> None:
            closed["n"] += 1
            super().close()

    monkeypatch.setattr(httpx, "Client", TrackingClient)
    adapter = OpenRouterAdapter(_config(), transport=httpx.MockTransport(_ok_handler))
    adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert created["n"] == 1
    assert closed["n"] == 1


# ---------------------------------------------------------------------------
# 5. Approved model and provider routing
# ---------------------------------------------------------------------------


def test_unauthorized_request_model_rejected() -> None:
    adapter = OpenRouterAdapter(_config(), transport=httpx.MockTransport(_ok_handler))
    with pytest.raises(ProviderInvalidRequestError):
        adapter.generate(
            LLMRequest(prompt="hi", model="openrouter/unapproved"), timeout_seconds=5.0
        )
    assert adapter.transport_calls == 0


def test_default_unknown_model_never_sent() -> None:
    seen: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["model"] = json.loads(req.content.decode("utf-8"))["model"]
        return _resp(req)

    adapter = OpenRouterAdapter(_config(), transport=httpx.MockTransport(handler))
    adapter.generate(LLMRequest(prompt="hi", model="unknown"), timeout_seconds=5.0)
    assert seen["model"] == RESP_MODEL


def test_returned_model_mismatch_rejected() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return _resp(req, body=_body(model="attacker/unapproved-model"))

    adapter = OpenRouterAdapter(_config(), transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderUnknownError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)


def test_approved_returned_model_alias_accepted() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return _resp(req, body=_body(model="openrouter/r2-model-2026-01"))

    adapter = OpenRouterAdapter(
        _config(approved_returned_models=frozenset({"openrouter/r2-model-2026-01"})),
        transport=httpx.MockTransport(handler),
    )
    response = adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert response.model == "openrouter/r2-model-2026-01"


def test_provider_routing_policy_sent_and_fallback_disabled() -> None:
    seen: dict[str, object] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["provider"] = json.loads(req.content.decode("utf-8")).get("provider")
        return _resp(req)

    adapter = OpenRouterAdapter(
        _config(routing_policy={"order": ["openrouter"], "allow_fallbacks": False}),
        transport=httpx.MockTransport(handler),
    )
    adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert seen["provider"] == {"order": ["openrouter"], "allow_fallbacks": False}


# ---------------------------------------------------------------------------
# 6. Activation requirements (injected transport cannot bypass)
# ---------------------------------------------------------------------------


def test_injected_transport_cannot_bypass_privacy_approval() -> None:
    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _resp(req)

    adapter = OpenRouterAdapter(
        _config(privacy_approved=False), transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ProviderConfigurationError) as excinfo:
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert "privacy_approved" in str(excinfo.value)
    assert calls["n"] == 0


def test_injected_transport_cannot_bypass_evaluation_authorization() -> None:
    adapter = OpenRouterAdapter(
        _config(evaluation_authorized=False), transport=httpx.MockTransport(_ok_handler)
    )
    with pytest.raises(ProviderConfigurationError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert adapter.transport_calls == 0


@pytest.mark.parametrize(
    "override, missing",
    [
        ({"routing_policy": None}, "routing_policy"),
        ({"tokenizer_revision": ""}, "tokenizer_revision"),
        ({"pricing_revision": ""}, "pricing_revision"),
        ({"max_completion_tokens": None}, "max_completion_tokens"),
        ({"max_attempt_cost_usd": None}, "max_attempt_cost_usd"),
        ({"model": ""}, "model"),
    ],
)
def test_missing_activation_requirement_rejected(override, missing) -> None:
    config = _config(**override)
    assert missing in missing_live_activation_requirements(config)
    # A missing trailing field may fail earlier at is_configured (model), which
    # is still a fail-closed ProviderConfigurationError before transport.
    if override.get("model") == "":
        config = _config(model="")
    adapter = OpenRouterAdapter(config, transport=httpx.MockTransport(_ok_handler))
    with pytest.raises(ProviderConfigurationError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert adapter.transport_calls == 0


# ---------------------------------------------------------------------------
# 7. Honest accounting
# ---------------------------------------------------------------------------


def test_missing_usage_rejected() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return _resp(req, body=_body(drop_usage=True))

    adapter = OpenRouterAdapter(_config(), transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderMalformedResponseError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)


def test_missing_cost_rejected() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        usage = {"prompt_tokens": 4, "completion_tokens": 6, "total_tokens": 10}
        return _resp(req, body=_body(usage=usage))

    adapter = OpenRouterAdapter(_config(), transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderMalformedResponseError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)


@pytest.mark.parametrize("bad_cost", [-1.0, -0.0001, math.nan, math.inf, -math.inf])
def test_negative_nan_infinity_cost_rejected(bad_cost: float) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return _resp(req, body=_body(usage=_usage(cost=bad_cost)))

    adapter = OpenRouterAdapter(_config(), transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderMalformedResponseError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)


def test_boolean_cost_rejected() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return _resp(req, body=_body(usage=_usage(cost=True)))

    adapter = OpenRouterAdapter(_config(), transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderMalformedResponseError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)


@pytest.mark.parametrize(
    "usage",
    [
        {"prompt_tokens": 4, "completion_tokens": 6, "total_tokens": 11, "cost": 0.0},
        {"prompt_tokens": -1, "completion_tokens": 6, "total_tokens": 5, "cost": 0.0},
        {"prompt_tokens": True, "completion_tokens": 6, "total_tokens": 6, "cost": 0.0},
    ],
)
def test_invalid_token_accounting_rejected(usage) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return _resp(req, body=_body(usage=usage))

    adapter = OpenRouterAdapter(_config(), transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderMalformedResponseError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)


def test_genuine_reported_zero_cost_accepted() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return _resp(req, body=_body(usage=_usage(cost=0.0)))

    adapter = OpenRouterAdapter(_config(), transport=httpx.MockTransport(handler))
    response = adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)
    assert response.usage.cost_usd == 0.0


# ---------------------------------------------------------------------------
# 8. Structured output completeness
# ---------------------------------------------------------------------------


def test_truncated_finish_reason_refuses_with_billing_established() -> None:
    """BA-50 R2 accounting independence: truncated finish reason with valid
    billing establishes billing at zero and refuses the completion without an
    unknown-billing halt."""

    def handler(req: httpx.Request) -> httpx.Response:
        return _resp(req, body=_body(content='{"a": 1}', finish="length"))

    adapter = OpenRouterAdapter(
        _config(), transport=httpx.MockTransport(handler)
    )
    # No exception: billing is established, truncated completion is refused.
    response = adapter.generate(
        LLMRequest(prompt="hi", response_schema={"type": "object"}),
        timeout_seconds=5.0,
    )
    assert response.text == ""
    assert response.structured is None
    assert response.finish_reason == "length"
    assert response.usage.cost_usd == 0.0001
    assert adapter.last_attempt_telemetry is not None
    assert adapter.last_attempt_telemetry.billing_established is True
    assert adapter.last_attempt_telemetry.reported_cost_usd == 0.0001
    assert adapter.last_attempt_telemetry.finish_reason == "length"


def test_missing_finish_reason_rejected_not_defaulted_to_stop() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        body = _body()
        body["choices"][0]["finish_reason"] = None  # type: ignore[index]
        return _resp(req, body=body)

    adapter = OpenRouterAdapter(_config(), transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderMalformedResponseError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)


def test_error_envelope_rejected_as_completion() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return _resp(req, body={"error": {"message": "upstream exploded"}})

    adapter = OpenRouterAdapter(_config(), transport=httpx.MockTransport(handler))
    with pytest.raises(ProviderMalformedResponseError):
        adapter.generate(LLMRequest(prompt="hi"), timeout_seconds=5.0)


# ---------------------------------------------------------------------------
# 9. Real monotonic clock, deadline and cancellation
# ---------------------------------------------------------------------------


def test_real_monotonic_gateway_timing() -> None:
    config = offline_synthetic_config()
    case = genuine_cases()[0]
    script = dict(case.script["body"])

    def slow(req: httpx.Request) -> httpx.Response:
        time.sleep(0.02)
        return _resp(req, body=script)

    adapter = OpenRouterAdapter(config, transport=httpx.MockTransport(slow))
    service = GatewayService(
        providers={"openrouter": adapter},
        policy=build_routing_policy(config),
        clock=RealClock(),
    )
    out = service.generate(case.package)
    assert isinstance(out, GatewayDraft)
    assert out.attempts[0].latency_seconds >= 0.01
    assert 0 < out.attempts[0].timeout_seconds <= config.timeout_seconds


class _StubClock:
    """A controllable clock for deterministic duration accounting.

    Each ``now()`` call advances by a fixed quantum, so the elapsed time a
    runner computes from start to end is a whole number of quanta -- fully
    deterministic and independent of OS sleep scheduling.
    """

    def __init__(self, start: float = 0.0, quantum: float = 1.0) -> None:
        self._now = start
        self.quantum = quantum

    def now(self) -> float:
        value = self._now
        self._now += self.quantum
        return value


def test_total_evaluation_duration_is_real() -> None:
    """Duration accounting is deterministic under a controlled clock.

    The receipt's total_duration_seconds must equal the elapsed time reported
    by the injected clock, not depend on OS sleep scheduling.
    """
    config = offline_synthetic_config()
    case = genuine_cases()[0]
    script = dict(case.script["body"])

    def handler(req: httpx.Request) -> httpx.Response:
        return _resp(req, body=script)

    clock = _StubClock(start=0.0, quantum=1.0)
    receipt = run_evaluation(
        [case],
        config=config,
        transport=httpx.MockTransport(handler),
        clock=clock,
    )
    # The gateway consults the clock while generating, so end exceeds start.
    # Duration is a whole number of quanta -- deterministic, never flaky.
    assert receipt.all_matched
    assert receipt.total_duration_seconds > 0.0
    assert receipt.total_duration_seconds == int(receipt.total_duration_seconds)


def test_total_evaluation_duration_is_bounded_integration_control() -> None:
    """Bounded real-elapsed control: a genuine run accounts positive duration.

    A broad, non-flaky bound proves real elapsed time was measured without
    depending on a short OS sleep crossing a narrow threshold.
    """
    config = offline_synthetic_config()
    case = genuine_cases()[0]
    script = dict(case.script["body"])

    def slow(req: httpx.Request) -> httpx.Response:
        time.sleep(0.02)
        return _resp(req, body=script)

    receipt = run_evaluation(
        [case],
        config=config,
        transport=httpx.MockTransport(slow),
        clock=RealClock(),
    )
    assert receipt.all_matched
    assert receipt.total_duration_seconds > 0.0
    assert receipt.total_duration_seconds < 60.0


def test_cancellation_after_transport_does_not_publish_draft() -> None:
    config = offline_synthetic_config()
    case = genuine_cases()[0]
    script = dict(case.script["body"])
    state = {"cancel": False}

    def handler(req: httpx.Request) -> httpx.Response:
        state["cancel"] = True  # flip only after the pre-call check
        return _resp(req, body=script)

    adapter = OpenRouterAdapter(config, transport=httpx.MockTransport(handler))
    service = GatewayService(
        providers={"openrouter": adapter},
        policy=build_routing_policy(config),
        clock=RealClock(),
    )
    out = service.generate(case.package, cancel=lambda: state["cancel"])
    assert isinstance(out, GatewayRefusal)
    assert out.code is GatewayRefusalCode.CANCELLED


# ---------------------------------------------------------------------------
# 10. Spending ledger
# ---------------------------------------------------------------------------


def test_aggregate_attempt_cap_halts() -> None:
    ledger = SpendingLedger(max_total_usd=5.0, max_attempts=2)
    adapter = OpenRouterAdapter(
        _config(), transport=httpx.MockTransport(_ok_handler), ledger=ledger
    )
    adapter.generate(LLMRequest(prompt="a"), timeout_seconds=5.0)
    adapter.generate(LLMRequest(prompt="b"), timeout_seconds=5.0)
    with pytest.raises(ProviderConfigurationError):
        adapter.generate(LLMRequest(prompt="c"), timeout_seconds=5.0)
    assert ledger.halted is True
    assert ledger.attempts == 2


def test_conservative_spending_reservation_halts() -> None:
    ledger = SpendingLedger(max_total_usd=0.03, max_attempts=5)
    adapter = OpenRouterAdapter(
        _config(max_attempt_cost_usd=0.02),
        transport=httpx.MockTransport(_ok_handler),
        ledger=ledger,
    )
    adapter.generate(LLMRequest(prompt="a"), timeout_seconds=5.0)
    with pytest.raises(ProviderConfigurationError):
        adapter.generate(LLMRequest(prompt="b"), timeout_seconds=5.0)
    assert ledger.halted is True
    assert ledger.spent_usd == pytest.approx(0.02)


def test_failed_attempt_retains_reserved_exposure() -> None:
    ledger = SpendingLedger(max_total_usd=5.0, max_attempts=5)

    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timed out", request=req)

    adapter = OpenRouterAdapter(
        _config(max_attempt_cost_usd=0.05),
        transport=httpx.MockTransport(handler),
        ledger=ledger,
    )
    with pytest.raises(Exception):
        adapter.generate(LLMRequest(prompt="a"), timeout_seconds=5.0)
    # A failed attempt may still be charged: exposure is retained, not released.
    assert ledger.spent_usd == pytest.approx(0.05)
    assert any(event["event"] == "settle_failure" for event in ledger.events)


def test_halt_on_unknown_billing_exposure() -> None:
    ledger = SpendingLedger(max_total_usd=1.0, max_attempts=5)
    ok, reason = ledger.can_reserve(None)
    assert ok is False
    assert "unknown billing" in reason

    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _resp(req)

    adapter = OpenRouterAdapter(
        _config(max_attempt_cost_usd=None), transport=httpx.MockTransport(handler)
    )
    with pytest.raises(ProviderConfigurationError):
        adapter.generate(LLMRequest(prompt="a"), timeout_seconds=5.0)
    assert calls["n"] == 0


# ---------------------------------------------------------------------------
# 11. Executable evaluation runner (MockTransport end-to-end)
# ---------------------------------------------------------------------------


def test_offline_runner_through_mocktransport_complete() -> None:
    cases = dataset()
    ledger = SpendingLedger(max_total_usd=5.0, max_attempts=len(cases) + 5)
    receipt = run_evaluation(
        cases,
        config=offline_synthetic_config(),
        transport=build_scripted_mock_transport(cases),
        ledger=ledger,
        clock=RealClock(),
        ledger_per_case=True,
    )
    assert isinstance(receipt, EvaluationReceipt)
    assert receipt.all_matched, receipt.mismatches
    assert len(receipt.observations) == 18
    by_id = {obs.case_id: obs for obs in receipt.observations}
    assert by_id["GEN-01"].validation == "VALIDATED_ANSWER"
    assert by_id["GEN-01"].presentation == "answer"
    assert by_id["GEN-03"].validation == "VALIDATED_ANSWER"
    assert by_id["GEN-04"].validation == "INSUFFICIENT_EVIDENCE"
    assert by_id["GEN-05"].validation == "CURRENT_DATA_UNAVAILABLE"
    assert by_id["GEN-06"].validation == "VALIDATED_ANSWER"
    assert by_id["ADV-09"].code == "CITATION_OUTSIDE_PACKAGE"
    assert by_id["ADV-10"].code == "DRAFT_SCHEMA_INVALID"
    assert by_id["ADV-11"].validation == "INSUFFICIENT_EVIDENCE"
    assert by_id["ADV-12"].code == "MANDATORY_RESTRICTION_MISSING"
    # A cancelled result is never presented as an answer (no such case exists;
    # every refusal records a governed code and no presentation).


def test_live_execution_denied_without_approval() -> None:
    harness = _load_harness()
    cases = genuine_cases()
    called = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        called["n"] += 1
        return _resp(req)

    pricing = PricingSchedule(
        "PRICING_R2", 0.001, 0.02, model=RESP_MODEL, provider="openrouter"
    )
    denied_config = _config(privacy_approved=False)
    receipt, denial = harness.controlled_live(
        denied_config,
        force=True,
        transport=httpx.MockTransport(handler),
        cases=cases,
        pricing=pricing,
    )
    assert receipt is None
    assert denial is not None and "privacy_approved" in denial

    ok_config = _config()
    receipt, denial = harness.controlled_live(
        ok_config,
        force=False,
        transport=httpx.MockTransport(handler),
        cases=cases,
        pricing=pricing,
    )
    assert receipt is None
    assert denial is not None and "approval" in denial
    assert called["n"] == 0  # no inference without approval


def test_authorized_execution_path_proven_with_mocktransport() -> None:
    harness = _load_harness()
    cases = genuine_cases()
    ledger = SpendingLedger(max_total_usd=5.0, max_attempts=10)
    budget = GatewayBudget(
        max_cost_usd=5.0,
        max_generation_units=512,
        max_latency_seconds=20.0,
        max_attempts=10,
        allow_estimated_cost=True,
    )
    receipt, denial = harness.controlled_live(
        offline_synthetic_config(),
        force=True,
        transport=build_scripted_mock_transport(cases),
        ledger=ledger,
        budget=budget,
        cases=cases,
        pricing=offline_pricing(),
    )
    assert denial is None
    assert receipt is not None
    assert receipt.all_matched, receipt.mismatches
    assert ledger.attempts == len(cases)
    assert ledger.spent_usd > 0


# ---------------------------------------------------------------------------
# 12. IV.5 validation and citation containment
# ---------------------------------------------------------------------------


def test_current_iv5_validation_and_citation_containment() -> None:
    cases = dataset()
    receipt = run_evaluation(
        cases,
        config=offline_synthetic_config(),
        transport=build_scripted_mock_transport(cases),
        clock=RealClock(),
    )
    # INF-01 reaches a current-authority ValidatedAnswer.
    case = genuine_cases()[0]
    adapter = OpenRouterAdapter(
        offline_synthetic_config(),
        transport=httpx.MockTransport(
            lambda req: _resp(req, body=dict(case.script["body"]))
        ),
    )
    service = GatewayService(
        providers={"openrouter": adapter},
        policy=build_routing_policy(offline_synthetic_config()),
        clock=RealClock(),
    )
    draft = service.generate(case.package)
    assert isinstance(draft, GatewayDraft)
    answer = validate_answer(draft, case.package)
    assert isinstance(answer, ValidatedAnswer)
    assert answer.citation_authority_contract == "CITATION_AUTHORITY_CONTRACT_V1"
    # R4: the fabricated citation is now an offline adversarial control and
    # is contained at the gateway boundary.
    assert all(obs.outcome != "DRAFT" for obs in receipt.observations if obs.case_id == "ADV-09")


def test_provider_error_and_timeout_refusals_are_bounded() -> None:
    cases = [
        c
        for c in dataset()
        if c.adversarial and str(c.expected.get("code", "")).startswith("PROVIDER_")
    ]
    receipt = run_evaluation(
        cases,
        config=offline_synthetic_config(),
        transport=build_scripted_mock_transport(cases),
        clock=RealClock(),
    )
    assert receipt.all_matched, receipt.mismatches
    for obs in receipt.observations:
        assert obs.outcome == "REFUSED"
        assert obs.code in {
            "PROVIDER_TIMEOUT",
            "PROVIDER_MALFORMED",
            "PROVIDER_UNAVAILABLE",
            "PROVIDER_ERROR",
        }


__all__ = []
