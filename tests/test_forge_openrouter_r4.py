"""BA-49 R4 controls — final operator execution path.

A. The documented CLI composition (preflight -> approved ledger -> serialized
   request -> mocked HTTP transport -> IV.5 answer -> persisted receipt ->
   exit code) reaches the HTTP boundary without replacing the engine
   (``controlled_live``, ``run_evaluation`` or ``GatewayService``).
B. Every genuine case is a distinct, independent inference question.
C. Actual serialized request exposure is bounded by the reserved pricing.
D. Empty, incomplete, duplicated and halted evaluations cannot pass.
E. Missing or unauthorized provider identity is refused by the approved route.
F. Unknown post-transmission billing halts every subsequent attempt.

No real network, no credential, no paid inference.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from app.forge.adapters.evaluation import (
    OFFLINE_MODEL,
    PROMPT_TOKEN_BOUND,
    SpendingLedger,
    build_routing_policy,
    build_scripted_mock_transport,
    genuine_cases,
    offline_pricing,
    offline_synthetic_config,
    run_evaluation,
    validated_reserve,
)
from app.forge.adapters.openrouter import (
    DEFAULT_API_ENDPOINT,
    OpenRouterAdapter,
    OpenRouterConfig,
    ProviderConfigurationError,
    ProviderUnknownError,
    UnknownBillingExposure,
    serialized_prompt_bound,
)
from app.forge.ask_cerebus.llm_gateway.draft import GatewayDraft
from app.forge.ask_cerebus.llm_gateway.service import GatewayService
from app.forge.providers.llm import LLMRequest

ROOT = Path(__file__).resolve().parents[1]
RESP_MODEL = "openrouter/r4-model"


def _load_harness():
    spec = importlib.util.spec_from_file_location(
        "ba49_r4_harness", ROOT / "scripts" / "forge_openrouter_preflight.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _config(**over: object) -> OpenRouterConfig:
    base: dict[str, object] = dict(
        enabled=True,
        api_endpoint=DEFAULT_API_ENDPOINT,
        api_key="sk-or-r4-secret",
        model=RESP_MODEL,
        timeout_seconds=20.0,
        max_completion_tokens=256,
        structured_output=True,
        pricing_revision="PRICING_R4",
        tokenizer_revision="TOKENIZER_R4",
        privacy_approved=True,
        evaluation_authorized=True,
        routing_policy={"order": ["openrouter"], "allow_fallbacks": False},
        approved_providers=frozenset({"openrouter"}),
        max_attempt_cost_usd=0.02,
    )
    base.update(over)
    return OpenRouterConfig(**base)  # type: ignore[arg-type]


def _json_response(body: dict[str, object], request: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200,
        content=json.dumps(body).encode("utf-8"),
        headers={"content-type": "application/json"},
        request=request,
    )


def _case_body(case) -> dict[str, object]:
    return dict(case.script["body"])


def _case_response(case, request: httpx.Request) -> httpx.Response:
    return _json_response(_case_body(case), request)


def _usage(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "prompt_tokens": 4,
        "completion_tokens": 6,
        "total_tokens": 10,
        "cost": 0.0001,
    }
    base.update(over)
    return base


# ---------------------------------------------------------------------------
# A. Real CLI composition reaches the mocked HTTP transport
# ---------------------------------------------------------------------------


def test_a_actual_cli_composition_reaches_mocked_transport(
    tmp_path, monkeypatch
) -> None:
    harness = _load_harness()
    for key, value in {
        "FORGE_OPENROUTER_ENABLED": "true",
        "FORGE_OPENROUTER_API_KEY": "sk-or-r4-synthetic",
        "FORGE_OPENROUTER_MODEL": OFFLINE_MODEL,
        "FORGE_OPENROUTER_TIMEOUT_SECONDS": "20",
        "FORGE_OPENROUTER_MAX_COMPLETION_TOKENS": "256",
        "FORGE_OPENROUTER_STRUCTURED_OUTPUT": "true",
        "FORGE_OPENROUTER_PRICING_REVISION": "PRICING_R4",
        "FORGE_OPENROUTER_TOKENIZER_REVISION": "TOKENIZER_R4",
        "FORGE_OPENROUTER_PRIVACY_APPROVED": "true",
        "FORGE_OPENROUTER_EVALUATION_AUTHORIZED": "true",
        "FORGE_OPENROUTER_ROUTING_POLICY": (
            '{"order": ["openrouter"], "allow_fallbacks": false}'
        ),
        "FORGE_OPENROUTER_INPUT_USD_PER_1K": "0.001",
        "FORGE_OPENROUTER_OUTPUT_USD_PER_1K": "0.02",
        "FORGE_OPENROUTER_MAX_ATTEMPT_COST_USD": "0.02",
        "FORGE_OPENROUTER_MAX_BUDGET_USD": "5",
        "FORGE_OPENROUTER_MAX_OUTBOUND_ATTEMPTS": "20",
        "FORGE_OPENROUTER_FORCE_CONTROLLED_LIVE": "1",
    }.items():
        monkeypatch.setenv(key, value)

    target = tmp_path / "CONTROLLED_LIVE_R4.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "forge_openrouter_preflight.py",
            "--mode",
            "controlled-live",
            "--receipt",
            str(target),
            "--transport-module",
            str(ROOT / "scripts" / "forge_r4_mock_transport.py"),
        ],
    )
    assert harness.main() == 0
    assert target.exists()

    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["extra"]["mode"] == "controlled-live"
    assert data["extra"]["transport"] == "MockTransport"
    assert data["implementation"] == "ba49-r4-openrouter-evaluation-engine"
    assert data["dataset_digest"].startswith("DATASET.")
    assert data["approval"]["api_key"] == "REDACTED"
    assert data["approval"]["model"] == OFFLINE_MODEL
    assert data["all_matched"] is True
    assert data["halted"] is False
    assert data["cost_basis"] == "COMMITTED_EXPOSURE_NOT_BILLED_COST"
    assert data["coverage"]["complete"] is True
    assert data["coverage"]["genuine_cases"] == 6
    by_id = {obs["case_id"]: obs for obs in data["observations"]}
    assert by_id["GEN-01"]["presentation"] == "answer"
    assert by_id["GEN-04"]["validation"] == "INSUFFICIENT_EVIDENCE"
    assert any(obs["reported_cost_usd"] is not None for obs in data["observations"])
    # Reserved exposure is never presented as the billed cost.
    assert data["total_reserved_usd"] <= data["total_exposure_usd"]


# ---------------------------------------------------------------------------
# A-extra. Attempt telemetry is serialized into the persisted receipt
# ---------------------------------------------------------------------------


def test_attempt_telemetry_serialized_into_receipt() -> None:
    """The CLI-to-receipt path populates and persists all 17 telemetry fields.

    Exercises the real runner (run_evaluation) through the MockTransport, not
    merely dataclass field existence. Distinguishes unavailable measurements
    (None) from observed zero (0).
    """

    config = offline_synthetic_config()
    case = genuine_cases()[0]

    def handler(req: httpx.Request) -> httpx.Response:
        return _case_response(case, req)

    ledger = SpendingLedger(max_total_usd=5.0, max_attempts=1)
    receipt = run_evaluation(
        [case],
        config=config,
        transport=httpx.MockTransport(handler),
        ledger=ledger,
    )
    assert receipt.all_matched, receipt.payload()
    assert len(receipt.observations) == 1
    obs = receipt.observations[0]
    tel = obs.attempt_telemetry

    # Case identity + attempt identity.
    assert obs.case_id == case.case_id
    assert tel["attempt_id"] is not None
    # HTTP status from the mocked response.
    assert tel["http_status"] == 200
    # Provider generation identity from the response envelope.
    assert tel["provider_generation_id"] == "gen-ba49"
    # Requested (approved) and returned model.
    assert tel["requested_model"] == config.model
    assert tel["returned_model"] == OFFLINE_MODEL
    # Returned downstream provider established by the route.
    assert tel["returned_provider"] == "openrouter"
    # Actual request exposure measured from serialized bytes.
    assert isinstance(tel["request_exposure_bytes"], int)
    assert tel["request_exposure_bytes"] > 0
    # Token accounting from usage; reasoning unavailable -> None (distinct
    # from an observed zero).
    assert tel["prompt_tokens"] is not None and tel["prompt_tokens"] >= 0
    assert tel["completion_tokens"] is not None and tel["completion_tokens"] >= 0
    assert tel["reasoning_tokens"] is None
    # Visible completion length and finish reason.
    assert isinstance(tel["visible_completion_size"], int)
    assert tel["finish_reason"] == "stop"
    # Billing status and exact reported charge (distinguish zero from None).
    assert tel["billing_established"] is True
    assert obs.reported_cost_usd == 0.0001
    # Latency measured by the real clock.
    assert tel["latency_seconds"] is not None and tel["latency_seconds"] >= 0.0
    # No rejection on a successful path.
    assert tel["rejection_stage"] is None
    assert tel["failure_reason"] is None

    # The receipt payload carries the nested telemetry object.
    payload_obs = receipt.payload()["observations"][0]
    assert "attempt_telemetry" in payload_obs
    assert payload_obs["attempt_telemetry"]["http_status"] == 200
    assert payload_obs["attempt_telemetry"]["billing_established"] is True


# ---------------------------------------------------------------------------
# B. Distinct, independent genuine inference questions
# ---------------------------------------------------------------------------


def test_b_every_genuine_case_has_distinct_request_and_expectation() -> None:
    config = offline_synthetic_config()
    cases = genuine_cases()
    assert len(cases) == 6
    assert len({case.case_id for case in cases}) == 6
    assert len({case.description for case in cases}) == 6
    assert len({case.package.package_id for case in cases}) == 6

    requests: list[bytes] = []
    for case in cases:
        seen: dict[str, bytes] = {}

        def handler(req: httpx.Request, case=case) -> httpx.Response:
            seen["body"] = req.content or b""
            return _case_response(case, req)

        adapter = OpenRouterAdapter(
            config,
            transport=httpx.MockTransport(handler),
            ledger=SpendingLedger(max_total_usd=5.0, max_attempts=1),
        )
        service = GatewayService(
            providers={"openrouter": adapter},
            policy=build_routing_policy(config),
        )
        out = service.generate(case.package)
        assert isinstance(out, GatewayDraft), (case.case_id, out.payload())
        requests.append(seen["body"])

        # The expectation is the package/question outcome, reproduced by the
        # shared runner (never a scripted label attached to a renamed case).
        receipt = run_evaluation(
            [case],
            config=config,
            transport=build_scripted_mock_transport([case]),
            ledger=SpendingLedger(max_total_usd=5.0, max_attempts=1),
        )
        assert receipt.all_matched, (case.case_id, receipt.payload())

    assert len(set(requests)) == len(requests)
    assert all(len(body) > 1024 for body in requests)


# ---------------------------------------------------------------------------
# C. Actual serialized exposure is bounded by reserved pricing
# ---------------------------------------------------------------------------


def test_c_actual_request_exposure_within_reserved_pricing() -> None:
    config = offline_synthetic_config()
    case = genuine_cases()[0]
    seen: dict[str, httpx.Request] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["request"] = req
        return _case_response(case, req)

    adapter = OpenRouterAdapter(
        config,
        transport=httpx.MockTransport(handler),
        ledger=SpendingLedger(max_total_usd=5.0, max_attempts=1),
    )
    service = GatewayService(
        providers={"openrouter": adapter},
        policy=build_routing_policy(config),
    )
    assert isinstance(service.generate(case.package), GatewayDraft)

    request = seen["request"]
    bound = serialized_prompt_bound(request)
    assert bound <= PROMPT_TOKEN_BOUND
    # The previous declared bound (512) did not cover the serialized request.
    assert bound > 512
    reserve = validated_reserve(config, offline_pricing(), bound)
    assert config.max_attempt_cost_usd is not None
    assert config.max_attempt_cost_usd >= reserve
    assert offline_pricing().reserve_usd(
        PROMPT_TOKEN_BOUND, config.max_completion_tokens or 1
    ) >= reserve

    # A supplied pricing record that does not bind is rejected, not defaulted.
    with pytest.raises(ValueError):
        replace(config, pricing=replace(offline_pricing(), provider="unapproved"))
    with pytest.raises(ValueError):
        replace(config, pricing=replace(offline_pricing(), model="openrouter/other"))

    # A reserve below the serialized exposure is rejected before transport.
    calls = {"n": 0}

    def counting(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _json_response(
            {
                "id": "g",
                "model": RESP_MODEL,
                "provider": "openrouter",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "ok"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": _usage(),
            },
            req,
        )

    under_reserved = replace(
        offline_synthetic_config(max_attempt_cost_usd=0.001),
        pricing=offline_pricing(),
    )
    adapter = OpenRouterAdapter(
        under_reserved,
        transport=httpx.MockTransport(counting),
        ledger=SpendingLedger(max_total_usd=5.0, max_attempts=1),
    )
    with pytest.raises(ProviderConfigurationError):
        adapter.generate(LLMRequest(prompt="a"), timeout_seconds=5.0)
    assert calls["n"] == 0

    # A request above the validated prompt bound is rejected before transport.
    oversized = offline_synthetic_config()
    adapter = OpenRouterAdapter(
        oversized,
        transport=httpx.MockTransport(counting),
        ledger=SpendingLedger(max_total_usd=5.0, max_attempts=1),
    )
    with pytest.raises(ProviderConfigurationError):
        adapter.generate(
            LLMRequest(prompt="x" * (PROMPT_TOKEN_BOUND * 2)),
            timeout_seconds=5.0,
        )
    assert calls["n"] == 0


# ---------------------------------------------------------------------------
# D. Empty, incomplete, duplicated and halted evaluations cannot pass
# ---------------------------------------------------------------------------


def test_d_empty_incomplete_duplicated_and_halted_cannot_pass() -> None:
    config = offline_synthetic_config()

    empty = run_evaluation(
        [],
        config=config,
        transport=build_scripted_mock_transport([]),
        ledger=SpendingLedger(max_total_usd=5.0, max_attempts=2),
    )
    assert empty.all_matched is False
    assert empty.coverage["complete"] is False

    one = run_evaluation(
        genuine_cases()[:1],
        config=config,
        transport=build_scripted_mock_transport(genuine_cases()[:1]),
        ledger=SpendingLedger(max_total_usd=5.0, max_attempts=2),
    )
    assert one.all_matched is True

    duplicated = replace(
        one, observations=[one.observations[0], one.observations[0]]
    )
    assert duplicated.all_matched is False
    assert duplicated.coverage["duplicate_case_ids"] == ["GEN-01"]

    incomplete = replace(one, expected_case_ids=["GEN-01", "GEN-02"])
    assert incomplete.all_matched is False
    assert incomplete.coverage["missing_case_ids"] == ["GEN-02"]

    halted_cases = genuine_cases()[:2]
    ledger = SpendingLedger(max_total_usd=0.02, max_attempts=2)
    halted = run_evaluation(
        halted_cases,
        config=config,
        transport=build_scripted_mock_transport(halted_cases),
        ledger=ledger,
    )
    assert ledger.halted is True
    assert halted.halted is True
    assert halted.all_matched is False
    assert halted.coverage["complete"] is False
    assert halted.not_transmitted_case_ids == ["GEN-02"]
    assert halted.coverage["missing_case_ids"] == []
    assert halted.payload()["coverage"]["not_transmitted_case_ids"] == ["GEN-02"]


# ---------------------------------------------------------------------------
# E. Missing or unauthorized provider identity
# ---------------------------------------------------------------------------


def test_e_missing_or_unauthorized_provider_identity_refused() -> None:
    config = offline_synthetic_config()
    case = genuine_cases()[0]

    without_provider = _case_body(case)
    del without_provider["provider"]
    ledger = SpendingLedger(max_total_usd=5.0, max_attempts=2)
    adapter = OpenRouterAdapter(
        config,
        transport=httpx.MockTransport(
            lambda req: _json_response(without_provider, req)
        ),
        ledger=ledger,
    )
    with pytest.raises(ProviderUnknownError):
        adapter.generate(LLMRequest(prompt="a"), timeout_seconds=5.0)
    # Unresolved routing/accounting after an attempt halts further attempts.
    assert ledger.halted is True

    unapproved = _case_body(case)
    unapproved["provider"] = "unapproved-provider"
    adapter = OpenRouterAdapter(
        config,
        transport=httpx.MockTransport(lambda req: _json_response(unapproved, req)),
        ledger=SpendingLedger(max_total_usd=5.0, max_attempts=2),
    )
    with pytest.raises(ProviderUnknownError):
        adapter.generate(LLMRequest(prompt="a"), timeout_seconds=5.0)

    approved = OpenRouterAdapter(
        config,
        transport=httpx.MockTransport(lambda req: _case_response(case, req)),
        ledger=SpendingLedger(max_total_usd=5.0, max_attempts=2),
    )
    response = approved.generate(LLMRequest(prompt="a"), timeout_seconds=5.0)
    assert response.model == config.model


# ---------------------------------------------------------------------------
# F. Unknown post-transmission billing halts subsequent attempts
# ---------------------------------------------------------------------------


def test_f_unknown_post_transmission_billing_halts_subsequent_attempts() -> None:
    config = offline_synthetic_config()
    ledger = SpendingLedger(max_total_usd=5.0, max_attempts=4)
    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _json_response(
            {
                "id": "g",
                "model": config.model,
                "provider": "openrouter",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "ok"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 4,
                    "completion_tokens": 6,
                    "total_tokens": 10,
                },
            },
            req,
        )

    adapter = OpenRouterAdapter(
        config, transport=httpx.MockTransport(handler), ledger=ledger
    )
    with pytest.raises(UnknownBillingExposure):
        adapter.generate(LLMRequest(prompt="a"), timeout_seconds=5.0)
    assert ledger.halted is True
    # The conservative reserve is retained as committed exposure; it is never
    # released just because the reported cost was unusable.
    assert ledger.spent_usd == pytest.approx(config.max_attempt_cost_usd)
    with pytest.raises(ProviderConfigurationError):
        adapter.generate(LLMRequest(prompt="b"), timeout_seconds=5.0)
    assert calls["n"] == 1

    # A response failure after transmission (timeout) also halts: no billing
    # metadata was established, so no further attempt may be made.
    ledger = SpendingLedger(max_total_usd=5.0, max_attempts=4)

    def timeout(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timed out", request=req)

    adapter = OpenRouterAdapter(
        config, transport=httpx.MockTransport(timeout), ledger=ledger
    )
    with pytest.raises(Exception):
        adapter.generate(LLMRequest(prompt="a"), timeout_seconds=5.0)
    assert ledger.halted is True

    # A known charge is preserved even when IV.5 later refuses the answer.
    only = [case for case in genuine_cases() if case.case_id == "GEN-04"]
    receipt = run_evaluation(
        only,
        config=config,
        transport=build_scripted_mock_transport(only),
        ledger=SpendingLedger(max_total_usd=5.0, max_attempts=2),
    )
    observation = receipt.observations[0]
    assert observation.validation == "INSUFFICIENT_EVIDENCE"
    assert observation.reported_cost_usd is not None
    assert observation.reported_cost_usd > 0
    assert receipt.all_matched is True
    assert receipt.total_reported_cost_usd > 0
