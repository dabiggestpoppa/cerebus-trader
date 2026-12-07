#!/usr/bin/env python3
"""BA-49 R3 OpenRouter evaluation harness — offline / preflight / controlled-live.

One evaluation runner (`app.forge.adapters.evaluation.run_evaluation`) is used
by every mode. It traverses the real governed path:

    synthetic authorized context -> GatewayService -> OpenRouterAdapter
      -> HTTP transport -> GatewayDraft guard -> IV.5 validate_answer
      -> Book V presentation (verified)

Modes:

  offline         Run the genuine dataset through the runner using
                  httpx.MockTransport, then the adversarial response-injection
                  controls with an isolated ledger per case. No credential, no
                  network, no charge. Proves the exact runner used by live mode.

  preflight       Validate every live-activation, privacy, routing, pricing,
                  tokenizer, completion-token, spending and pricing-schedule
                  requirement. Makes no inference request.

  controlled-live Execute genuine inference against the real provider through
                  the governed gateway. Requires (a) every live-activation
                  requirement, (b) a spending ledger, (c) a validated pricing
                  schedule and (d) explicit operator approval
                  (FORGE_OPENROUTER_FORCE_CONTROLLED_LIVE=1). Only the frozen
                  genuine dataset is executed; adversarial response-injection
                  controls are offline-only.

No protected corpus material is ever sent. Receipts never contain prompts,
credentials or provider bodies.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.forge.adapters.evaluation import (  # noqa: E402
    PROMPT_TOKEN_BOUND,
    PROPOSED_MAX_BUDGET_USD,
    PROPOSED_MAX_OUTBOUND_ATTEMPTS,
    PROPOSED_COMPLETION_TOKEN_LIMIT,
    EvaluationReceipt,
    PricingSchedule,
    RealClock,
    adversarial_cases,
    build_scripted_mock_transport,
    genuine_cases,
    merge_receipts,
    offline_pricing,
    offline_synthetic_config,
    run_evaluation,
    validated_reserve,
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
# Case selection (BA-50 R3 qualification)
# ---------------------------------------------------------------------------


def select_cases(cases, case_id: str):
    """Select exactly one genuine case by id, failing closed on an unknown id.

    The selector is an operator convenience for a bounded single-case
    qualification run. It never invents a case, never widens the dataset and
    never alters the frozen expected outcome: it returns a one-element tuple
    drawn from the same frozen case objects the full run uses.
    """

    case_list = list(cases)
    available = tuple(case.case_id for case in case_list)
    if not case_id:
        return tuple(case_list)
    if case_id not in available:
        raise ValueError(
            f"unknown case id {case_id!r}; available: {', '.join(available)}"
        )
    return tuple(case for case in case_list if case.case_id == case_id)


# ---------------------------------------------------------------------------
# Pricing
# ---------------------------------------------------------------------------


def pricing_from_environment(config: OpenRouterConfig) -> PricingSchedule:
    """Build the validated pricing schedule from operator configuration.

    A missing price is not defaulted to zero: the reserve cannot be derived, so
    preflight fails closed.
    """

    input_price = _float_env("FORGE_OPENROUTER_INPUT_USD_PER_1K", -1.0)
    output_price = _float_env("FORGE_OPENROUTER_OUTPUT_USD_PER_1K", -1.0)
    if input_price < 0 or output_price < 0:
        raise ValueError(
            "validated pricing is not configured "
            "(FORGE_OPENROUTER_INPUT_USD_PER_1K / FORGE_OPENROUTER_OUTPUT_USD_PER_1K)"
        )
    approved = sorted(config.approved_provider_set())
    if len(approved) != 1:
        raise ValueError(
            "exactly one approved downstream provider is required to bind "
            f"the pricing record (got {approved or 'none'})"
        )
    return PricingSchedule(
        revision=config.pricing_revision,
        input_usd_per_1k=input_price,
        output_usd_per_1k=output_price,
        model=config.model,
        provider=approved[0],
    )


# ---------------------------------------------------------------------------
# Preflight
# ---------------------------------------------------------------------------


def _budget_envelope(config: OpenRouterConfig) -> dict[str, float | int | str]:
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
        "prompt_token_bound": PROMPT_TOKEN_BOUND,
    }


def preflight_problems(
    config: OpenRouterConfig, pricing: PricingSchedule | None = None
) -> list[str]:
    """Return every unmet live-activation / spending / pricing requirement."""

    try:
        schedule = pricing if pricing is not None else pricing_from_environment(config)
    except ValueError:
        schedule = None

    problems = list(missing_live_activation_requirements(config, pricing=schedule))
    envelope = _budget_envelope(config)
    if not math.isfinite(float(envelope["max_budget_usd"])) or float(
        envelope["max_budget_usd"]
    ) <= 0:
        problems.append("max_budget_usd must be finite and > 0")
    if isinstance(envelope["max_outbound_attempts"], bool) or int(
        envelope["max_outbound_attempts"]
    ) < 1:
        problems.append("max_outbound_attempts must be >= 1")
    if int(envelope["max_completion_tokens"]) < 1:
        problems.append("max_completion_tokens must be >= 1")

    configured = float(envelope["max_attempt_cost_usd"])
    if not math.isfinite(configured) or configured < 0:
        problems.append("max_attempt_cost_usd must be finite and >= 0")
    elif configured == 0 and (
        schedule is None
        or schedule.input_usd_per_1k != 0
        or schedule.output_usd_per_1k != 0
    ):
        # A zero internal allowance is honest only for a verified zero-price
        # route; both pricing directions must be zero.
        problems.append(
            "max_attempt_cost_usd must be > 0 unless the route price is zero"
        )

    try:
        reserve = (
            validated_reserve(config, schedule, PROMPT_TOKEN_BOUND)
            if schedule is not None
            else None
        )
    except ValueError as exc:
        problems.append(f"pricing: {exc}")
    else:
        if reserve is not None and configured + 1e-12 < reserve:
            problems.append(
                "max_attempt_cost_usd is below the validated pricing reserve "
                f"(${reserve:.8f})"
            )
    return problems


def run_preflight() -> int:
    print("== BA-49 R3 live preflight (no inference) ==")
    config = openrouter_config_from_environment()

    print(f"enabled                = {config.enabled}")
    print(f"api_endpoint           = {config.api_endpoint}")
    print(
        "endpoint_allowlisted   = "
        f"{config.api_endpoint in {DEFAULT_API_ENDPOINT, 'https://eu.openrouter.ai/api/v1/chat/completions'}}"
    )
    print(f"model                  = {config.model!r}")
    print(f"api_key_set            = {bool(config.api_key.strip())}")
    print(f"privacy_approved       = {config.privacy_approved}")
    print(f"evaluation_authorized  = {config.evaluation_authorized}")
    print(f"pricing_revision       = {config.pricing_revision!r}")
    print(f"tokenizer_revision     = {config.tokenizer_revision!r}")
    print(f"max_completion_tokens  = {config.max_completion_tokens}")
    print(
        "routing_policy         = "
        f"{json.dumps(dict(config.routing_policy)) if config.routing_policy else None}"
    )
    print(f"max_attempt_cost_usd   = {config.max_attempt_cost_usd}")
    print(f"budget_envelope        = {json.dumps(_budget_envelope(config), sort_keys=True)}")

    try:
        schedule = pricing_from_environment(config)
        reserve = validated_reserve(config, schedule, PROMPT_TOKEN_BOUND)
    except ValueError as exc:
        schedule = None
        print(f"derived_pricing_reserve = unavailable ({exc})")
    else:
        print(
            "derived_pricing_reserve = "
            f"${reserve:.8f} "
            f"(input ${schedule.input_usd_per_1k}/1k, output ${schedule.output_usd_per_1k}/1k)"
        )

    problems = preflight_problems(config, pricing=schedule)
    if problems:
        print("preflight: live activation is NOT satisfied:")
        for problem in problems:
            print(f"  - {problem}")
        print(
            "\nSet all of FORGE_OPENROUTER_ENABLED=true, FORGE_OPENROUTER_API_KEY, "
            "FORGE_OPENROUTER_MODEL, FORGE_OPENROUTER_PRIVACY_APPROVED=true, "
            "FORGE_OPENROUTER_EVALUATION_AUTHORIZED=true, "
            "FORGE_OPENROUTER_PRICING_REVISION, FORGE_OPENROUTER_TOKENIZER_REVISION, "
            "FORGE_OPENROUTER_MAX_COMPLETION_TOKENS, FORGE_OPENROUTER_ROUTING_POLICY, "
            "FORGE_OPENROUTER_INPUT_USD_PER_1K, FORGE_OPENROUTER_OUTPUT_USD_PER_1K and "
            "FORGE_OPENROUTER_MAX_ATTEMPT_COST_USD before live use."
        )
        return 1

    _ok("preflight: every live-activation, pricing and spending requirement is satisfied")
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
    pricing: PricingSchedule | None = None,
    case_selector: str = "",
) -> tuple[EvaluationReceipt | None, str | None]:
    """Execute genuine inference through the governed gateway when authorized.

    Returns ``(receipt, None)`` on execution, or ``(None, reason)`` when denied.
    ``transport=None`` uses the real HTTPS client; tests pass a MockTransport to
    exercise the authorised path without network access.
    """

    # Real inference requires a spending ledger; it is never optional. The
    # refusal precedes every other activation check so a real attempt can
    # never be composed without one.
    if transport is None and ledger is None:
        return None, "real execution requires a spending ledger"

    problems = preflight_problems(config, pricing)
    if problems:
        return None, "activation requirements not satisfied: " + "; ".join(problems)
    if not force:
        return None, (
            f"operator execution approval missing ({_FORCE_ENV}=1 is required)"
        )

    case_list = list(cases) if cases is not None else list(genuine_cases())
    if any(case.adversarial for case in case_list):
        return None, "adversarial response injection cases are offline-only"

    schedule = pricing if pricing is not None else pricing_from_environment(config)
    reserve = validated_reserve(config, schedule, PROMPT_TOKEN_BOUND)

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
            "pricing_revision": schedule.revision,
            "derived_reserve_usd": reserve,
            "case_selector": case_selector or None,
        },
    )
    return receipt, None


def _load_transport_module(path: str, cases):
    """Load an isolated mock transport from an operator-supplied module file.

    The module must expose ``build_transport(cases)``. It is used only to
    prove the real CLI composition end to end at the HTTP boundary without
    any outbound network request.
    """

    spec = importlib.util.spec_from_file_location("forge_operator_transport", path)
    if spec is None or spec.loader is None:
        raise ValueError(f"cannot load transport module: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    builder = getattr(module, "build_transport", None)
    if not callable(builder):
        raise ValueError(
            f"transport module {path} does not expose build_transport(cases)"
        )
    return builder(cases)


def run_controlled_live(
    receipt_path: str = "", transport_module: str = "", case_id: str = ""
) -> int:
    print("== BA-49 R4 controlled-live evaluation ==")
    force = os.getenv(_FORCE_ENV, "").strip() in ("1", "true", "yes")
    print(f"{_FORCE_ENV} = {os.getenv(_FORCE_ENV) or '(unset)'}")

    preflight_rc = run_preflight()
    if preflight_rc != 0:
        return _fail("controlled-live blocked: preflight requirements not satisfied")

    config = openrouter_config_from_environment()
    try:
        schedule = pricing_from_environment(config)
        config = replace(config, pricing=schedule)
    except ValueError as exc:
        return _fail(f"controlled-live blocked: pricing: {exc}")

    # The approved spending ledger is constructed here, in the trusted CLI
    # composition, from the validated operator budget envelope. It exists
    # before any execution is requested, so real transport can never run
    # without one.
    envelope = _budget_envelope(config)
    ledger = SpendingLedger(
        max_total_usd=float(envelope["max_budget_usd"]),
        max_attempts=int(envelope["max_outbound_attempts"]),
        max_attempts_per_case=int(envelope["max_attempts_per_case"]),
    )
    print(
        "spending_ledger        = constructed "
        f"(budget ${ledger.max_total_usd}, max attempts {ledger.max_attempts})"
    )

    try:
        cases = select_cases(genuine_cases(), case_id)
    except ValueError as exc:
        return _fail(f"controlled-live blocked: case selector: {exc}")
    if case_id:
        print(f"case_selector         = {case_id} (single genuine case)")
    try:
        transport = (
            _load_transport_module(transport_module, cases)
            if transport_module
            else None
        )
    except (ValueError, OSError) as exc:
        return _fail(f"controlled-live blocked: transport module: {exc}")
    if transport is not None:
        print("transport              = isolated mock transport (no outbound network)")

    receipt, denial = controlled_live(
        config,
        force=force,
        transport=transport,
        ledger=ledger,
        cases=cases,
        pricing=schedule,
        case_selector=case_id,
    )
    if receipt is None:
        return _fail(f"controlled-live refused: {denial}")

    # Persist the receipt before evaluating it, so a mismatch is still recorded.
    _write_receipt(receipt, receipt_path or None)
    _print_receipt(receipt)
    if not receipt.all_matched:
        return _fail(
            "controlled-live evaluation did not pass acceptance: "
            + ", ".join(receipt.mismatches)
        )
    _ok(
        f"controlled-live evaluation executed {len(receipt.observations)} cases; "
        f"{receipt.total_attempts} attempts; committed exposure "
        f"${receipt.total_exposure_usd:.8f}"
    )
    return 0


# ---------------------------------------------------------------------------
# Offline
# ---------------------------------------------------------------------------


def run_offline(receipt_path: str = "", case_id: str = "") -> int:
    """Run genuine inference and adversarial controls through the real runner."""

    print("== BA-49 R3 offline evaluation (httpx.MockTransport) ==")
    config = offline_synthetic_config()

    try:
        genuine = select_cases(genuine_cases(), case_id)
    except ValueError as exc:
        return _fail(f"offline blocked: case selector: {exc}")
    if case_id:
        print(f"case_selector          = {case_id} (adversarial controls skipped)")
    genuine_ledger = SpendingLedger(
        max_total_usd=PROPOSED_MAX_BUDGET_USD,
        max_attempts=len(genuine) + 5,
        max_attempts_per_case=1,
    )
    genuine_receipt = run_evaluation(
        genuine,
        config=config,
        transport=build_scripted_mock_transport(genuine),
        ledger=genuine_ledger,
        clock=RealClock(),
        live=False,
        extra={
            "mode": "offline",
            "suite": "genuine",
            "transport": "httpx.MockTransport",
        },
    )

    # A single-case qualification run isolates the selected genuine case; the
    # adversarial response-injection controls remain their own offline suite
    # and are never silently mixed into a one-case receipt.
    receipts = [genuine_receipt]
    if not case_id:
        adversarial = adversarial_cases()
        adversarial_ledger = SpendingLedger(
            max_total_usd=PROPOSED_MAX_BUDGET_USD,
            max_attempts=1,
            max_attempts_per_case=1,
        )
        receipts.append(
            run_evaluation(
                adversarial,
                config=config,
                transport=build_scripted_mock_transport(adversarial),
                ledger=adversarial_ledger,
                clock=RealClock(),
                live=False,
                ledger_per_case=True,
                extra={
                    "mode": "offline",
                    "suite": "adversarial",
                    "transport": "httpx.MockTransport",
                },
            )
        )

    receipt = merge_receipts(
        receipts,
        extra={
            "mode": "offline",
            "transport": "httpx.MockTransport",
            "genuine_ledger": genuine_ledger.payload(),
            "case_selector": case_id or None,
        },
    )
    _print_receipt(receipt)
    _write_receipt(receipt, receipt_path or None)
    if not receipt.all_matched:
        return _fail("offline evaluation mismatches: " + ", ".join(receipt.mismatches))
    if not receipt.coverage["complete"]:
        return _fail(f"offline evaluation coverage incomplete: {receipt.coverage}")
    _ok(
        f"offline evaluation: {len(receipt.observations)} cases matched; "
        f"{receipt.total_attempts} attempts; logged provider cost "
        f"${receipt.total_provider_cost_usd:.8f}"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="BA-49 R3 OpenRouter evaluation harness")
    parser.add_argument(
        "--mode",
        choices=("offline", "preflight", "controlled-live"),
        required=True,
        help="Harness mode.",
    )
    parser.add_argument(
        "--receipt",
        default="",
        help=(
            "Path to write the machine-readable evaluation receipt "
            "(offline/controlled-live). controlled-live persists here."
        ),
    )
    parser.add_argument(
        "--case",
        default="",
        help=(
            "Optional single genuine case id (for example GEN-01) for a bounded "
            "qualification run. Unknown ids fail closed. With --mode offline "
            "the adversarial controls are skipped."
        ),
    )
    parser.add_argument(
        "--transport-module",
        default="",
        help=(
            "Optional path to an isolated mock transport module exposing "
            "build_transport(cases). Used only to prove controlled-live "
            "composition at the HTTP boundary with no outbound network."
        ),
    )
    args = parser.parse_args()

    if args.mode == "offline":
        return run_offline(args.receipt, args.case)
    if args.mode == "preflight":
        return run_preflight()
    if args.mode == "controlled-live":
        return run_controlled_live(args.receipt, args.transport_module, args.case)
    return _fail(f"unknown mode: {args.mode}")


if __name__ == "__main__":
    raise SystemExit(main())
