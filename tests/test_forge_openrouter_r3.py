"""BA-49 R3 acceptance controls — first-inference release candidate.

Exactly twelve named controls, one per mandatory R3 correction. No skips, no
xfails, no assertion-free drivers. All network-free: the HTTPX client path uses
``httpx.MockTransport`` and the runner uses injected transports. No credential
and no real provider call.
"""

from __future__ import annotations

import importlib.util
import json
import math
from pathlib import Path

import httpx
import pytest

from app.forge.adapters.evaluation import (
    ADVERSARIAL,
    GENUINE,
    PROMPT_TOKEN_BOUND,
    PricingSchedule,
    RealClock,
    adversarial_cases,
    build_routing_policy,
    build_scripted_mock_transport,
    genuine_cases,
    merge_receipts,
    offline_pricing,
    offline_synthetic_config,
    run_evaluation,
    validated_reserve,
)
from app.forge.adapters.openrouter import (
    DEFAULT_API_ENDPOINT,
    OpenRouterAdapter,
    OpenRouterConfig,
    SpendingLedger,
    UnknownBillingExposure,
    missing_live_activation_requirements,
)
from app.forge.ask_cerebus.answer.schema import ValidatedAnswer
from app.forge.ask_cerebus.answer.service import validate_answer
from app.forge.ask_cerebus.llm_gateway.draft import GatewayDraft
from app.forge.ask_cerebus.llm_gateway.service import GatewayService
from app.forge.providers.errors import (
    ProviderConfigurationError,
    ProviderMalformedResponseError,
    ProviderUnknownError,
)
from app.forge.providers.llm import LLMRequest

ROOT = Path(__file__).resolve().parents[1]
RESP_MODEL = "openrouter/r3-model"


def _load_harness():
    spec = importlib.util.spec_from_file_location(
        "ba49_r3_harness", ROOT / "scripts/forge_openrouter_preflight.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _config(**over: object) -> OpenRouterConfig:
    base: dict[str, object] = dict(
        enabled=True,
        api_endpoint=DEFAULT_API_ENDPOINT,
        api_key="sk-or-r3-secret",
        model=RESP_MODEL,
        timeout_seconds=20.0,
        max_completion_tokens=256,
        structured_output=True,
        pricing_revision="PRICING_R3",
        tokenizer_revision="TOKENIZER_R3",
        privacy_approved=True,
        evaluation_authorized=True,
        routing_policy={"order": ["openrouter"], "allow_fallbacks": False},
        approved_providers=frozenset({"openrouter"}),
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
    drop_cost: bool = False,
    provider: str | None = None,
) -> dict[str, object]:
    body: dict[str, object] = {
        "id": "gen-r3",
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": finish,
            }
        ],
    }
    if drop_cost:
        body["usage"] = {
            "prompt_tokens": 4,
            "completion_tokens": 6,
            "total_tokens": 10,
        }
    else:
        body["usage"] = dict(usage) if usage is not None else _usage()
    # BA-49 R4: a successful response must establish the approved
    # downstream provider identity.
    body["provider"] = provider or "openrouter"
    return body


def _resp(
    req: httpx.Request,
    *,
    status: int = 200,
    body: dict[str, object] | None = None,
) -> httpx.Response:
    raw = json.dumps(body or _body()).encode("utf-8")
    return httpx.Response(
        status,
        content=raw,
        headers={"content-type": "application/json"},
        request=req,
    )


def _ok_handler(req: httpx.Request) -> httpx.Response:
    return _resp(req)


def _offline_receipt():
    """Genuine (aggregate ledger) + adversarial (isolated ledger) receipts."""

    config = offline_synthetic_config()
    genuine = genuine_cases()
    genuine_ledger = SpendingLedger(
        max_total_usd=5.0, max_attempts=len(genuine) + 5, max_attempts_per_case=1
    )
    genuine_receipt = run_evaluation(
        genuine,
        config=config,
        transport=build_scripted_mock_transport(genuine),
        ledger=genuine_ledger,
        clock=RealClock(),
        extra={"mode": "offline", "suite": "genuine"},
    )
    adversarial = adversarial_cases()
    adversarial_ledger = SpendingLedger(
        max_total_usd=5.0, max_attempts=1, max_attempts_per_case=1
    )
    adversarial_receipt = run_evaluation(
        adversarial,
        config=config,
        transport=build_scripted_mock_transport(adversarial),
        ledger=adversarial_ledger,
        clock=RealClock(),
        ledger_per_case=True,
        extra={"mode": "offline", "suite": "adversarial"},
    )
    return merge_receipts(
        [genuine_receipt, adversarial_receipt],
        extra={"mode": "offline", "transport": "httpx.MockTransport"},
    )


# ---------------------------------------------------------------------------
# R3.1 Unknown billing halts every subsequent outbound attempt
# ---------------------------------------------------------------------------


def test_r3_1_unknown_billing_halts_subsequent_outbound_attempts() -> None:
    ledger = SpendingLedger(max_total_usd=1.0, max_attempts=5)
    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _resp(req, body=_body(drop_cost=True))

    adapter = OpenRouterAdapter(
        _config(max_attempt_cost_usd=0.01),
        transport=httpx.MockTransport(handler),
        ledger=ledger,
    )
    with pytest.raises(UnknownBillingExposure) as excinfo:
        adapter.generate(LLMRequest(prompt="a"), timeout_seconds=5.0)
    assert isinstance(excinfo.value, ProviderMalformedResponseError)
    assert calls["n"] == 1
    assert ledger.halted is True
    assert "unknown billing" in ledger.halt_reason

    # The halt is immediate: no second transport call is ever made.
    with pytest.raises(ProviderConfigurationError) as denied:
        adapter.generate(LLMRequest(prompt="b"), timeout_seconds=5.0)
    assert "halted" in str(denied.value)
    assert calls["n"] == 1


# ---------------------------------------------------------------------------
# R3.2 Reserve overrun halts every subsequent outbound attempt
# ---------------------------------------------------------------------------


def test_r3_2_reserve_overrun_halts_subsequent_outbound_attempts() -> None:
    # Reported cost above the reserve halts even inside a large budget.
    overrun = SpendingLedger(max_total_usd=10.0, max_attempts=5)
    overrun.reserve(0.01)
    overrun.settle_success(0.01, 0.02)
    assert overrun.halted is True
    assert "reserve" in overrun.halt_reason

    # A reserve that would exceed the finite budget halts before the call.
    ledger = SpendingLedger(max_total_usd=0.015, max_attempts=5)
    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return _resp(req)

    adapter = OpenRouterAdapter(
        _config(max_attempt_cost_usd=0.01),
        transport=httpx.MockTransport(handler),
        ledger=ledger,
    )
    adapter.generate(LLMRequest(prompt="a"), timeout_seconds=5.0)
    with pytest.raises(ProviderConfigurationError):
        adapter.generate(LLMRequest(prompt="b"), timeout_seconds=5.0)
    assert calls["n"] == 1
    assert ledger.halted is True
    assert ledger.spent_usd == pytest.approx(0.01)


# ---------------------------------------------------------------------------
# R3.3 Real execution requires a spending ledger
# ---------------------------------------------------------------------------


def test_r3_3_real_execution_requires_spending_ledger() -> None:
    harness = _load_harness()

    # A real (non-injected) adapter refuses before any transport is opened.
    live_adapter = OpenRouterAdapter(_config())
    with pytest.raises(ProviderConfigurationError) as excinfo:
        live_adapter.generate(LLMRequest(prompt="a"), timeout_seconds=5.0)
    assert "spending ledger" in str(excinfo.value)

    # The runner refuses a live composition with no ledger.
    with pytest.raises(ValueError) as runner_error:
        run_evaluation(
            genuine_cases()[:1],
            config=_config(),
            transport=None,
            live=True,
            ledger=None,
        )
    assert "spending ledger" in str(runner_error.value)

    # The operator harness refuses before execution.
    receipt, denial = harness.controlled_live(
        _config(),
        force=True,
        transport=None,
        ledger=None,
        cases=genuine_cases()[:1],
        pricing=PricingSchedule(
            "PRICING_R3",
            0.001,
            0.02,
            model=RESP_MODEL,
            provider="openrouter",
        ),
    )
    assert receipt is None
    assert denial is not None and "spending ledger" in denial


# ---------------------------------------------------------------------------
# R3.4 Finite budgets and validated pricing-based reserves
# ---------------------------------------------------------------------------


def test_r3_4_non_finite_budget_and_reserve_rejected() -> None:
    for bad in (math.inf, -math.inf, math.nan, True):
        with pytest.raises(ValueError):
            SpendingLedger(max_total_usd=bad, max_attempts=5)  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        OpenRouterConfig(
            enabled=True,
            api_endpoint=DEFAULT_API_ENDPOINT,
            api_key="k",
            model=RESP_MODEL,
            timeout_seconds=math.inf,
            max_completion_tokens=16,
            pricing_revision="P",
            tokenizer_revision="T",
            privacy_approved=True,
            evaluation_authorized=True,
            routing_policy={"order": ["openrouter"], "allow_fallbacks": False},
            max_attempt_cost_usd=0.01,
        )

    with pytest.raises(ValueError):
        OpenRouterConfig(
            enabled=True,
            api_endpoint=DEFAULT_API_ENDPOINT,
            api_key="k",
            model=RESP_MODEL,
            timeout_seconds=10.0,
            max_completion_tokens=16,
            pricing_revision="P",
            tokenizer_revision="T",
            privacy_approved=True,
            evaluation_authorized=True,
            routing_policy={"order": ["openrouter"], "allow_fallbacks": False},
            max_attempt_cost_usd=math.inf,
        )

    ledger = SpendingLedger(max_total_usd=1.0, max_attempts=5)
    ok, reason = ledger.can_reserve(math.nan)
    assert ok is False and "invalid conservative reserve" in reason


# ---------------------------------------------------------------------------
# R3.5 Reserves derived from validated pricing and token bounds
# ---------------------------------------------------------------------------


def test_r3_5_reserve_is_derived_from_validated_pricing() -> None:
    schedule = PricingSchedule(
        "R3-PRICE",
        input_usd_per_1k=0.002,
        output_usd_per_1k=0.03,
        model=RESP_MODEL,
        provider="openrouter",
    )
    config = _config(
        pricing_revision="R3-PRICE",
        max_completion_tokens=100,
        max_attempt_cost_usd=0.02,
    )
    expected = round((50 / 1000.0) * 0.002 + (100 / 1000.0) * 0.03, 8)
    assert validated_reserve(config, schedule, 50) == expected

    # A revision mismatch is never silently accepted.
    mismatched = _config(pricing_revision="OTHER", max_attempt_cost_usd=0.02)
    with pytest.raises(ValueError):
        validated_reserve(mismatched, schedule, 50)

    # Non-finite or negative prices cannot produce a reserve.
    with pytest.raises(ValueError):
        PricingSchedule("R3-PRICE", input_usd_per_1k=-0.001, output_usd_per_1k=0.03)
    with pytest.raises(ValueError):
        PricingSchedule("R3-PRICE", input_usd_per_1k=math.nan, output_usd_per_1k=0.03)

    # The offline config's reserve is exactly the schedule-derived value.
    offline = offline_synthetic_config()
    assert offline.max_attempt_cost_usd == validated_reserve(
        offline, offline_pricing(), PROMPT_TOKEN_BOUND
    )


# ---------------------------------------------------------------------------
# R3.6 Unauthorized provider fallback prohibited
# ---------------------------------------------------------------------------


def test_r3_6_unauthorized_provider_fallback_prohibited() -> None:
    permissive = _config(
        routing_policy={"order": ["openrouter"], "allow_fallbacks": True}
    )
    assert "routing_policy.allow_fallbacks" in missing_live_activation_requirements(
        permissive
    )
    adapter = OpenRouterAdapter(
        permissive, transport=httpx.MockTransport(_ok_handler)
    )
    with pytest.raises(ProviderConfigurationError):
        adapter.generate(LLMRequest(prompt="a"), timeout_seconds=5.0)
    assert adapter.transport_calls == 0

    seen: dict[str, object] = {}

    def recording(req: httpx.Request) -> httpx.Response:
        seen["provider"] = json.loads(req.content.decode("utf-8")).get("provider")
        return _resp(req)

    approved = OpenRouterAdapter(_config(), transport=httpx.MockTransport(recording))
    approved.generate(LLMRequest(prompt="a"), timeout_seconds=5.0)
    assert seen["provider"] == {"order": ["openrouter"], "allow_fallbacks": False}

    # A response served by an unapproved provider is an unauthorized fallback.
    def evil(req: httpx.Request) -> httpx.Response:
        return _resp(req, body=_body(provider="unapproved-provider"))

    with pytest.raises(ProviderUnknownError):
        OpenRouterAdapter(_config(), transport=httpx.MockTransport(evil)).generate(
            LLMRequest(prompt="a"), timeout_seconds=5.0
        )

    def good(req: httpx.Request) -> httpx.Response:
        return _resp(req, body=_body(provider="openrouter"))

    response = OpenRouterAdapter(
        _config(), transport=httpx.MockTransport(good)
    ).generate(LLMRequest(prompt="a"), timeout_seconds=5.0)
    assert response.model == RESP_MODEL


# ---------------------------------------------------------------------------
# R3.7 Genuine inference separated from adversarial response injection
# ---------------------------------------------------------------------------


def test_r3_7_genuine_and_adversarial_suites_separated() -> None:
    genuine = genuine_cases()
    adversarial = adversarial_cases()
    assert all(case.suite == GENUINE and not case.adversarial for case in genuine)
    assert all(case.suite == ADVERSARIAL and case.adversarial for case in adversarial)
    assert all(case.case_id.startswith("GEN-") for case in genuine)
    assert all(case.case_id.startswith("ADV-") for case in adversarial)
    assert not ({case.case_id for case in genuine} & {case.case_id for case in adversarial})
    assert len(genuine) == 6
    assert len(adversarial) == 12
    # Every adversarial control is offline-only and is never expected to
    # produce a validated answer; every genuine case is a well-formed draft
    # that is never an injected transport failure.
    assert all(case.script.get("body") for case in genuine)
    assert all(
        "raise" not in case.script and "raw_body" not in case.script
        for case in genuine
    )
    assert all(case.expected.get("kind") != "validated_answer" for case in adversarial)


# ---------------------------------------------------------------------------
# R3.8 Adversarial injection is never presented as genuine inference
# ---------------------------------------------------------------------------


def test_r3_8_adversarial_injection_not_presented_as_genuine() -> None:
    receipt = _offline_receipt()
    genuine_observations = [obs for obs in receipt.observations if obs.suite == GENUINE]
    adversarial_observations = [
        obs for obs in receipt.observations if obs.suite == ADVERSARIAL
    ]
    assert len(genuine_observations) == 6
    assert len(adversarial_observations) == 12
    assert all(obs.matched for obs in genuine_observations)
    assert all(obs.matched for obs in adversarial_observations)
    # Genuine refusals are governed package/draft codes, never injected
    # provider-failure codes.
    genuine_codes = {obs.code for obs in genuine_observations if obs.code}
    assert genuine_codes <= {
        "INSUFFICIENT_EVIDENCE",
        "CURRENT_DATA_UNAVAILABLE",
    }
    # An injected provider failure never produces an answer presentation.
    assert all(obs.presentation != "answer" for obs in adversarial_observations)
    # The payload never labels an adversarial observation as genuine.
    payload = receipt.payload()
    assert all(
        observation["adversarial"]
        == (observation["suite"] == ADVERSARIAL)
        for observation in payload["observations"]
    )

    harness = _load_harness()
    denied_receipt, denial = harness.controlled_live(
        offline_synthetic_config(),
        force=True,
        transport=build_scripted_mock_transport(adversarial_cases()),
        ledger=SpendingLedger(max_total_usd=5.0, max_attempts=10),
        cases=adversarial_cases(),
        pricing=offline_pricing(),
    )
    assert denied_receipt is None
    assert denial is not None and "offline-only" in denial


# ---------------------------------------------------------------------------
# R3.9 Supported numerical case passes IV.5
# ---------------------------------------------------------------------------


def test_r3_9_supported_numerical_case_passes_iv5() -> None:
    config = offline_synthetic_config()
    case = next(case for case in genuine_cases() if case.case_id == "GEN-02")
    explained = dict(case.script["body"])

    adapter = OpenRouterAdapter(
        config,
        transport=httpx.MockTransport(lambda req: _resp(req, body=explained)),
    )
    service = GatewayService(
        providers={"openrouter": adapter},
        policy=build_routing_policy(config),
        clock=RealClock(),
    )
    draft = service.generate(case.package)
    assert isinstance(draft, GatewayDraft)
    answer = validate_answer(draft, case.package)
    assert isinstance(answer, ValidatedAnswer)
    assert answer.numbers and answer.numbers[0].value_text == "58%"

    receipt = run_evaluation(
        [case],
        config=config,
        transport=build_scripted_mock_transport([case]),
        clock=RealClock(),
    )
    observation = receipt.observations[0]
    assert observation.validation == "VALIDATED_ANSWER"
    assert observation.presentation == "answer"
    assert observation.matched is True


# ---------------------------------------------------------------------------
# R3.10 Receipt coverage
# ---------------------------------------------------------------------------


def test_r3_10_receipt_covers_every_case() -> None:
    receipt = _offline_receipt()
    coverage = receipt.coverage
    assert coverage["cases_expected"] == 18
    assert coverage["cases_observed"] == 18
    assert coverage["missing_case_ids"] == []
    assert coverage["not_transmitted_case_ids"] == []
    assert coverage["duplicate_case_ids"] == []
    assert coverage["genuine_cases"] == 6
    assert coverage["adversarial_cases"] == 12
    assert coverage["complete"] is True
    assert receipt.missing_case_ids == []
    assert receipt.not_transmitted_case_ids == []

    payload = receipt.payload()
    assert payload["coverage"] == coverage
    assert len(payload["observations"]) == 18
    assert {obs["suite"] for obs in payload["observations"]} == {GENUINE, ADVERSARIAL}


# ---------------------------------------------------------------------------
# R3.11 Presentation verification
# ---------------------------------------------------------------------------


def test_r3_11_presentation_verification() -> None:
    receipt = _offline_receipt()
    assert receipt.presentation_verified is True
    by_id = {obs.case_id: obs for obs in receipt.observations}

    for case_id in ("GEN-01", "GEN-02"):
        assert by_id[case_id].presentation == "answer"
        assert by_id[case_id].presentation_verified is True
    for case_id in ("GEN-04", "GEN-05"):
        assert by_id[case_id].presentation == "refusal"
        assert by_id[case_id].presentation_verified is True
    # The answerable historical question is presented as an answer.
    assert by_id["GEN-06"].presentation == "answer"
    assert by_id["GEN-06"].presentation_verified is True
    # Gateway-boundary refusals never reach presentation.
    for case_id in ("ADV-09", "ADV-10"):
        assert by_id[case_id].presentation is None
        assert by_id[case_id].presentation_verified is None

    assert receipt.payload()["presentation_verified"] is True


# ---------------------------------------------------------------------------
# R3.12 Controlled-live receipt persistence
# ---------------------------------------------------------------------------


def test_r3_12_controlled_live_persists_receipt(tmp_path, monkeypatch) -> None:
    harness = _load_harness()
    monkeypatch.setenv("FORGE_OPENROUTER_FORCE_CONTROLLED_LIVE", "1")
    # The trusted CLI composition now derives the validated pricing record and
    # the approved spending ledger before invoking execution.
    monkeypatch.setenv("FORGE_OPENROUTER_MODEL", RESP_MODEL)
    monkeypatch.setenv(
        "FORGE_OPENROUTER_ROUTING_POLICY",
        '{"order": ["openrouter"], "allow_fallbacks": false}',
    )
    monkeypatch.setenv("FORGE_OPENROUTER_PRICING_REVISION", "PRICING_R4")
    monkeypatch.setenv("FORGE_OPENROUTER_INPUT_USD_PER_1K", "0.001")
    monkeypatch.setenv("FORGE_OPENROUTER_OUTPUT_USD_PER_1K", "0.02")
    monkeypatch.setattr(harness, "run_preflight", lambda: 0)

    receipt, denial = harness.controlled_live(
        offline_synthetic_config(),
        force=True,
        transport=build_scripted_mock_transport(genuine_cases()),
        ledger=SpendingLedger(max_total_usd=5.0, max_attempts=10),
        cases=genuine_cases(),
        pricing=offline_pricing(),
    )
    assert denial is None and receipt is not None
    assert receipt.all_matched, receipt.mismatches

    monkeypatch.setattr(harness, "controlled_live", lambda *a, **k: (receipt, None))
    target = tmp_path / "CONTROLLED_LIVE_RECEIPT.json"
    assert harness.run_controlled_live(str(target)) == 0
    assert target.exists()

    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["contract"] == "OPENROUTER_EVALUATION_RECEIPT_V1"
    assert data["extra"]["mode"] == "controlled-live"
    assert data["all_matched"] is True
    assert data["coverage"]["complete"] is True
    assert data["coverage"]["genuine_cases"] == 6
    assert data["coverage"]["adversarial_cases"] == 0
    assert len(data["observations"]) == 6


__all__ = []
