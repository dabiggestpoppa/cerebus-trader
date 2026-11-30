#!/usr/bin/env python3
"""BA-49 R2 OpenRouter evaluation harness — offline / preflight / controlled-live.

One evaluation runner (`app.forge.adapters.evaluation.run_evaluation`) is used
by every mode. It traverses the real governed path:

    synthetic authorized context -> GatewayService -> OpenRouterAdapter
      -> HTTP transport -> GatewayDraft guard -> IV.5 validate_answer
      -> Book V presentation

Modes:

  offline         Run the complete synthetic dataset through the runner using
                  httpx.MockTransport. No credential, no network, no charge.
                  Proves the exact runner used by live mode end-to-end.

  preflight       Validate every live-activation, privacy, routing, pricing,
                  tokenizer, completion-token and spending requirement. Makes
                  no inference request.

  controlled-live Execute genuine inference against the real provider through
                  the governed gateway. Requires (a) every live-activation
                  requirement and (b) explicit operator approval
                  (FORGE_OPENROUTER_FORCE_CONTROLLED_LIVE=1). Uses only the
                  frozen synthetic dataset, bounds attempts / completion tokens
                  and conservatively reserves spending before every attempt.

No protected corpus material is ever sent. Receipts never contain prompts,
credentials or provider bodies.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.forge.adapters.evaluation import (  # noqa: E402
    PROPOSED_MAX_BUDGET_USD,
    PROPOSED_MAX_OUTBOUND_ATTEMPTS,
    PROPOSED_COMPLETION_TOKEN_LIMIT,
    PROPOSED_MAX_ATTEMPT_COST_USD,
    EvaluationReceipt,
    RealClock,
    build_scripted_mock_transport,
    dataset,
    genuine_cases,
    offline_synthetic_config,
    run_evaluation,
)
from app.forge.adapters.openrouter import (  # noqa: E402
    DEFAULT_API_ENDPOINT,
    OpenRouterConfig,
    SpendingLedger,
    missing_live_activation_requirements,
    openrouter_config_from_environment,
)
from app.forge.ask_cerebus.llm_gateway.budget import GatewayBudget  # noqa: E402

#: Explicit operator approval for real inference execution.
_FORCE_ENV = "FORGE_OPENROUTER_FORCE_CONTROLLED_LIVE"


def _fail(message: str) -> int:
    print(f"FAIL: {message}", file=sys.stderr)
    return 1


def _ok(message: str) -> None:
    print(f"OK: {message}")


def _float_env(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _print_receipt(receipt: EvaluationReceipt) -> None:
    print(json.dumps(receipt.payload(), indent=2, sort_keys=False))


def _write_receipt(receipt: EvaluationReceipt, path: str | None) -> None:
    if not path:
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(receipt.payload(), indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    print(f"receipt written to {target}")


# ---------------------------------------------------------------------------
# Offline
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------


def _budget_envelope(config: OpenRouterConfig) -> dict[str, float | int]:
    return {
        "max_budget_usd": _float_env("FORGE_OPENROUTER_MAX_BUDGET_USD", PROPOSED_MAX_BUDGET_USD),
        "max_outbound_attempts": _int_env(
            "FORGE_OPENROUTER_MAX_OUTBOUND_ATTEMPTS", PROPOSED_MAX_OUTBOUND_ATTEMPTS
        ),
        "max_attempts_per_case": 1,
        "max_completion_tokens": config.max_completion_tokens
        if config.max_completion_tokens is not None
        else 0,
        "max_attempt_cost_usd": config.max_attempt_cost_usd
        if config.max_attempt_cost_usd is not None
        else 0.0,
    }


def preflight_problems(config: OpenRouterConfig) -> list[str]:
    """Return every unmet live-activation / spending requirement."""

    problems = list(missing_live_activation_requirements(config))
    envelope = _budget_envelope(config)
    if envelope["max_budget_usd"] <= 0:
        problems.append("max_budget_usd must be > 0")
    if envelope["max_outbound_attempts"] < 1:
        problems.append("max_outbound_attempts must be >= 1")
    if envelope["max_completion_tokens"] < 1:
        problems.append("max_completion_tokens must be >= 1")
    if envelope["max_attempt_cost_usd"] <= 0:
        problems.append("max_attempt_cost_usd must be > 0")
    return problems


def run_preflight() -> int:
    print("== BA-49 R2 live preflight (no inference) ==")
    config = openrouter_config_from_environment()

    print(f"enabled                = {config.enabled}")
    print(f"api_endpoint           = {config.api_endpoint}")
    print(f"endpoint_allowlisted   = {config.api_endpoint in {DEFAULT_API_ENDPOINT, 'https://eu.openrouter.ai/api/v1/chat/completions'}}")
    print(f"model                  = {config.model!r}")
    print(f"api_key_set            = {bool(config.api_key.strip())}")
    print(f"privacy_approved       = {config.privacy_approved}")
    print(f"evaluation_authorized  = {config.evaluation_authorized}")
    print(f"pricing_revision       = {config.pricing_revision!r}")
    print(f"tokenizer_revision     = {config.tokenizer_revision!r}")
    print(f"max_completion_tokens  = {config.max_completion_tokens}")
    print(f"routing_policy         = {json.dumps(dict(config.routing_policy)) if config.routing_policy else None}")
    print(f"max_attempt_cost_usd   = {config.max_attempt_cost_usd}")
    print(f"budget_envelope        = {json.dumps(_budget_envelope(config), sort_keys=True)}")

    problems = preflight_problems(config)
    if problems:
        print("preflight: live activation is NOT satisfied:")
        for problem in problems:
            print(f"  - {problem}")
        print(
            "\nSet all of FORGE_OPENROUTER_ENABLED=true, FORGE_OPENROUTER_API_KEY, "
            "FORGE_OPENROUTER_MODEL, FORGE_OPENROUTER_PRIVACY_APPROVED=true, "
            "FORGE_OPENROUTER_EVALUATION_AUTHORIZED=true, "
            "FORGE_OPENROUTER_PRICING_REVISION, FORGE_OPENROUTER_TOKENIZER_REVISION, "
            "FORGE_OPENROUTER_MAX_COMPLETION_TOKENS, FORGE_OPENROUTER_ROUTING_POLICY "
            "and FORGE_OPENROUTER_MAX_ATTEMPT_COST_USD before live use."
        )
        return 1

    _ok("preflight: every live-activation and spending requirement is satisfied")
    print("Note: preflight makes no inference request.")
    return 0


# ---------------------------------------------------------------------------
# Controlled-live (executable; operator gated)
# ---------------------------------------------------------------------------


def controlled_live(
    config: OpenRouterConfig,
    *,
    force: bool,
    transport=None,
    ledger: SpendingLedger | None = None,
    budget: GatewayBudget | None = None,
    cases=None,
    clock=RealClock(),
) -> tuple[EvaluationReceipt | None, str | None]:
    """Execute genuine inference through the governed gateway when authorized.

    Returns ``(receipt, None)`` on execution, or ``(None, reason)`` when denied.
    ``transport=None`` uses the real HTTPS client; tests pass a MockTransport to
    exercise the authorised path without network access.
    """

    problems = preflight_problems(config)
    if problems:
        return None, "activation requirements not satisfied: " + "; ".join(problems)
    if not force:
        return None, (
            f"operator execution approval missing ({_FORCE_ENV}=1 is required)"
        )

    case_list = list(cases) if cases is not None else list(genuine_cases())
    envelope = _budget_envelope(config)
    ledger = ledger or SpendingLedger(
        max_total_usd=float(envelope["max_budget_usd"]),
        max_attempts=int(envelope["max_outbound_attempts"]),
        max_attempts_per_case=1,
    )
    budget = budget or GatewayBudget(
        max_cost_usd=float(envelope["max_budget_usd"]),
        max_generation_units=max(1, int(envelope["max_completion_tokens"])),
        max_latency_seconds=config.timeout_seconds,
        max_attempts=int(envelope["max_outbound_attempts"]),
        allow_estimated_cost=True,
    )
    receipt = run_evaluation(
        case_list,
        config=config,
        transport=transport,
        ledger=ledger,
        clock=clock,
        budget=budget,
        live=transport is None,
        extra={
            "mode": "controlled-live",
            "transport": "real-https" if transport is None else type(transport).__name__,
            "operator_force": True,
            "budget_envelope": envelope,
        },
    )
    return receipt, None


def run_controlled_live() -> int:
    print("== BA-49 R2 controlled-live evaluation ==")
    force = os.getenv(_FORCE_ENV, "").strip() in ("1", "true", "yes")
    print(f"{_FORCE_ENV} = {os.getenv(_FORCE_ENV) or '(unset)'}")

    preflight_rc = run_preflight()
    if preflight_rc != 0:
        return _fail("controlled-live blocked: preflight requirements not satisfied")

    config = openrouter_config_from_environment()
    receipt, denial = controlled_live(config, force=force, transport=None)
    if receipt is None:
        return _fail(f"controlled-live refused: {denial}")

    _print_receipt(receipt)
    if not receipt.all_matched:
        return _fail(
            "controlled-live evaluation mismatches: " + ", ".join(receipt.mismatches)
        )
    _ok(
        f"controlled-live evaluation executed {len(receipt.observations)} cases; "
        f"{receipt.total_attempts} attempts; spent ${receipt.total_spent_usd:.8f}"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="BA-49 R2 OpenRouter evaluation harness")
    parser.add_argument(
        "--mode",
        choices=("offline", "preflight", "controlled-live"),
        required=True,
        help="Harness mode.",
    )
    parser.add_argument(
        "--receipt",
        default="",
        help="Optional path to write the machine-readable evaluation receipt (offline/controlled-live).",
    )
    args = parser.parse_args()

    if args.mode == "offline":
        return run_offline(args.receipt)
    if args.mode == "preflight":
        return run_preflight()
    if args.mode == "controlled-live":
        return run_controlled_live()
    return _fail(f"unknown mode: {args.mode}")


def run_offline(receipt_path: str = "") -> int:
    """Run the complete dataset through the real runner via MockTransport."""

    print("== BA-49 R2 offline evaluation (httpx.MockTransport) ==")
    cases = dataset()
    config = offline_synthetic_config()
    ledger = SpendingLedger(
        max_total_usd=PROPOSED_MAX_BUDGET_USD,
        max_attempts=len(cases) + 5,
        max_attempts_per_case=1,
    )
    receipt = run_evaluation(
        cases,
        config=config,
        transport=build_scripted_mock_transport(cases),
        ledger=ledger,
        clock=RealClock(),
        live=False,
        extra={"mode": "offline", "transport": "httpx.MockTransport"},
    )
    _print_receipt(receipt)
    _write_receipt(receipt, receipt_path or None)
    if not receipt.all_matched:
        return _fail("offline evaluation mismatches: " + ", ".join(receipt.mismatches))
    _ok(
        f"offline evaluation: {len(receipt.observations)} cases matched; "
        f"{receipt.total_attempts} attempts; logged provider cost "
        f"${receipt.total_provider_cost_usd:.8f}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
