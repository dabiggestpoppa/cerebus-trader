"""BA-50 R3 — Nemotron qualification preparation (configuration B).

Proves, offline and with no credential:

- the single-case selector returns exactly one frozen genuine case and fails
  closed on an unknown id;
- configuration B parses from the environment and satisfies every
  live-activation, pricing and spending requirement;
- the configuration-B route is single-attempt, single-provider and has no paid
  fallback;
- the zero-expenditure prohibition halts on a sub-tolerance positive charge
  under configuration B and publishes no answer;
- the real CLI composition (selector -> runner -> IV.5 -> persisted receipt)
  writes exactly one observation for the selected case;
- the NVIDIA free-endpoint logging policy remains explicitly documented.

No live request is transmitted.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import httpx
import pytest

from dataclasses import replace

from app.forge.adapters.openrouter import (
    AttemptPricing,
    OpenRouterAdapter,
    SpendingLedger,
    openrouter_config_from_environment,
)
from app.forge.adapters.evaluation import (
    build_routing_policy,
    genuine_cases,
    offline_pricing,
    validated_reserve,
)
from app.forge.providers.llm import LLMRequest

ROOT = Path(__file__).resolve().parents[1]
CONFIG_B_MODEL = "nvidia/nemotron-3.5-super-vl:free"
EVIDENCE = ROOT / "implementation/forge/book_iv/provider_live_evaluation_3"


def _load_harness():
    spec = importlib.util.spec_from_file_location(
        "ba50_r3_harness", ROOT / "scripts" / "forge_openrouter_preflight.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _config_b_environment() -> dict[str, str]:
    return {
        "FORGE_OPENROUTER_ENABLED": "true",
        "FORGE_OPENROUTER_API_KEY": "test-config-b-not-a-credential",
        "FORGE_OPENROUTER_MODEL": CONFIG_B_MODEL,
        "FORGE_OPENROUTER_TIMEOUT_SECONDS": "180",
        "FORGE_OPENROUTER_MAX_COMPLETION_TOKENS": "8192",
        "FORGE_OPENROUTER_STRUCTURED_OUTPUT": "true",
        "FORGE_OPENROUTER_REASONING_EFFORT": "low",
        "FORGE_OPENROUTER_PRICING_REVISION": "PRICING_REVISION_ZERO_OBSERVED_V1",
        "FORGE_OPENROUTER_TOKENIZER_REVISION": "TOKENIZER_REVISION_UNSPECIFIED_V1",
        "FORGE_OPENROUTER_PRIVACY_APPROVED": "true",
        "FORGE_OPENROUTER_EVALUATION_AUTHORIZED": "true",
        "FORGE_OPENROUTER_ROUTING_POLICY": (
            '{"order": ["nvidia"], "allow_fallbacks": false}'
        ),
        "FORGE_OPENROUTER_APPROVED_RETURNED_MODELS": CONFIG_B_MODEL,
        "FORGE_OPENROUTER_INPUT_USD_PER_1K": "0",
        "FORGE_OPENROUTER_OUTPUT_USD_PER_1K": "0",
        "FORGE_OPENROUTER_MAX_ATTEMPT_COST_USD": "0",
        "FORGE_OPENROUTER_MAX_BUDGET_USD": "0.01",
        "FORGE_OPENROUTER_MAX_OUTBOUND_ATTEMPTS": "1",
    }


@pytest.fixture()
def config_b(monkeypatch):
    for key, value in _config_b_environment().items():
        monkeypatch.setenv(key, value)
    return openrouter_config_from_environment()


# ---------------------------------------------------------------------------
# Single-case selector
# ---------------------------------------------------------------------------


def test_selector_returns_exactly_the_requested_case():
    harness = _load_harness()
    cases = genuine_cases()
    selected = harness.select_cases(cases, "GEN-03")
    assert len(selected) == 1
    assert selected[0].case_id == "GEN-03"
    # Identity is preserved: the selector narrows, it never rebuilds the case.
    assert selected[0] is next(case for case in cases if case.case_id == "GEN-03")
    assert sorted(case.case_id for case in selected[0:1]) == ["GEN-03"]


def test_selector_without_id_returns_the_whole_frozen_population():
    harness = _load_harness()
    cases = genuine_cases()
    assert harness.select_cases(cases, "") == tuple(cases)


def test_selector_refuses_unknown_case_id():
    harness = _load_harness()
    with pytest.raises(ValueError) as excinfo:
        harness.select_cases(genuine_cases(), "GEN-99")
    message = str(excinfo.value)
    assert "GEN-99" in message
    assert "GEN-01" in message


# ---------------------------------------------------------------------------
# Configuration B
# ---------------------------------------------------------------------------


def test_configuration_b_parses_every_declared_parameter(config_b):
    assert config_b.model == CONFIG_B_MODEL
    assert config_b.max_completion_tokens == 8192
    assert config_b.reasoning_effort == "low"
    assert config_b.timeout_seconds == 180.0
    assert config_b.max_attempt_cost_usd == 0.0
    assert config_b.structured_output is True


def test_configuration_b_satisfies_every_preflight_requirement(config_b):
    harness = _load_harness()
    assert harness.preflight_problems(config_b) == []


def test_configuration_b_route_is_single_provider_without_fallback(config_b):
    policy = build_routing_policy(config_b)
    assert len(policy.routes) == 1
    route = policy.routes[0]
    assert len(route.candidates) == 1
    candidate = route.candidates[0]
    assert candidate.provider_name == "openrouter"
    assert candidate.model == CONFIG_B_MODEL
    assert candidate.max_attempts == 1
    assert route.total_deadline_seconds == 180.0
    # The adapter's own approved downstream set admits NVIDIA only.
    assert config_b.approved_provider_set() == frozenset({"nvidia"})


def test_configuration_b_derived_reserve_is_exactly_zero(config_b):
    schedule = offline_pricing().__class__(
        revision=config_b.pricing_revision,
        input_usd_per_1k=0,
        output_usd_per_1k=0,
        model=config_b.model,
        provider="nvidia",
    )
    assert validated_reserve(config_b, schedule, 8192) == 0


def _bound_config_b(config):
    """Bind the verified zero-price pricing record, as the CLI does for live use."""

    return replace(
        config,
        pricing=AttemptPricing(
            revision=config.pricing_revision,
            input_usd_per_1k=0,
            output_usd_per_1k=0,
            model=config.model,
            provider="nvidia",
        ),
    )


def _config_b_response(cost: float) -> httpx.Response:
    body = {
        "id": "gen-config-b",
        "model": CONFIG_B_MODEL,
        "provider": "Nvidia",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": '{"sections": []}'},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 10,
            "completion_tokens": 20,
            "total_tokens": 30,
            "cost": cost,
        },
    }
    return httpx.Response(
        200,
        json=body,
        headers={"content-type": "application/json"},
        request=httpx.Request("POST", "https://openrouter.ai/api/v1/chat/completions"),
    )


def test_configuration_b_prohibits_a_sub_tolerance_positive_charge(config_b):
    """Zero expenditure is not a label: 4e-10 USD still halts and publishes nothing."""

    ledger = SpendingLedger(max_total_usd=0.01, max_attempts=1)

    def handler(req: httpx.Request) -> httpx.Response:
        return _config_b_response(0.0000000004)

    adapter = OpenRouterAdapter(_bound_config_b(config_b), transport=handler, ledger=ledger)
    response = adapter.generate(
        LLMRequest(prompt="synthetic qualification", response_schema={"type": "object"}),
        timeout_seconds=5.0,
    )

    assert ledger.halted is True
    assert "prohibited positive charge on a zero-cost route" in ledger.halt_reason
    # No successful answer is published after a prohibited charge.
    assert response.structured is None
    assert response.text == ""
    assert adapter.last_attempt_telemetry is not None
    assert adapter.last_attempt_telemetry.rejection_stage == "settle"
    assert adapter.last_attempt_telemetry.billing_established is True
    assert adapter.last_attempt_telemetry.reported_cost_usd == 0.0000000004


def test_configuration_b_accepts_a_verified_zero_charge(config_b):
    ledger = SpendingLedger(max_total_usd=0.01, max_attempts=1)

    def handler(req: httpx.Request) -> httpx.Response:
        return _config_b_response(0.0)

    adapter = OpenRouterAdapter(_bound_config_b(config_b), transport=handler, ledger=ledger)
    response = adapter.generate(
        LLMRequest(prompt="synthetic qualification", response_schema={"type": "object"}),
        timeout_seconds=5.0,
    )
    assert ledger.halted is False
    assert response.structured == {"sections": []}
    assert ledger.spent_usd == 0.0


# ---------------------------------------------------------------------------
# CLI composition with the selector
# ---------------------------------------------------------------------------


def test_single_case_cli_writes_one_case_receipt(tmp_path, monkeypatch):
    harness = _load_harness()
    target = tmp_path / "RECEIPT_QUALIFICATION_B.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "forge_openrouter_preflight.py",
            "--mode",
            "offline",
            "--case",
            "GEN-02",
            "--receipt",
            str(target),
        ],
    )
    assert harness.main() == 0
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["extra"]["case_selector"] == "GEN-02"
    assert len(data["observations"]) == 1
    assert data["observations"][0]["case_id"] == "GEN-02"
    assert data["coverage"]["adversarial_cases"] == 0
    assert data["coverage"]["complete"] is True


def test_single_case_cli_unknown_id_fails_without_receipt(tmp_path, monkeypatch, capsys):
    harness = _load_harness()
    target = tmp_path / "SHOULD_NOT_EXIST.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "forge_openrouter_preflight.py",
            "--mode",
            "offline",
            "--case",
            "GEN-42",
            "--receipt",
            str(target),
        ],
    )
    assert harness.main() == 1
    assert not target.exists()
    assert "unknown case id" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# Privacy / logging policy is documented, not implied
# ---------------------------------------------------------------------------


def test_nvidia_free_endpoint_logging_policy_is_documented():
    text = (EVIDENCE / "QUALIFICATION_CONFIG_B.md").read_text(encoding="utf-8")
    assert "logging policy" in text.lower()
    for requirement in (
        "Only synthetic, non-proprietary evaluation context may be transmitted",
        "No proprietary CEREBUS material may be sent",
        "No personal data may be sent",
        "No protected research may be sent",
    ):
        assert requirement in text, requirement
    assert "8192" in text
    assert "180" in text
    assert "allow_fallbacks" in text
