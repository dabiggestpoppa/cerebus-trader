#!/usr/bin/env python3
"""BA-49 OpenRouter preflight harness — offline / live-preflight / controlled-live.

Three executable modes:

  offline     Run the OpenRouter adapter unit + e2e tests with no network.
              Synthetic transports only; no credential, no provider call.

  preflight   Validate that live activation would be fail-closed safe without
              making any network call: endpoint allowlisted, explicit model,
              privacy_approved, evaluation_authorized, API key present.

  controlled-live   Dry-run readiness confirmation for a separately authorized
              live evaluation. Validates everything short of the transport call
              and prints the exact environment required. Does NOT contact
              OpenRouter unless the (operator-gated) FORGE_OPENROUTER_FORCE
              override is set; even then, no paid request is made by default.

No paid requests, no protected corpus transmission, no production deployment.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.forge.adapters.openrouter import (  # noqa: E402
    DEFAULT_API_ENDPOINT,
    UNKNOWN_COST_USD,
    OpenRouterConfig,
    openrouter_config_from_environment,
)
from app.forge.providers.errors import (  # noqa: E402
    ProviderConfigurationError,
)

OPENROUTER_TEST_FILES = (
    "tests/test_forge_openrouter_adapter.py",
    "tests/test_forge_openrouter_e2e.py",
)

# Environment override that, when set to "1", permits the controlled-live mode
# to proceed past the dry-run boundary. Separately authorized live evaluation
# remains outside the scope of this harness; this flag only documents readiness.
_FORCE_ENV = "FORGE_OPENROUTER_FORCE_CONTROLLED_LIVE"


def _fail(message: str) -> int:
    print(f"FAIL: {message}", file=sys.stderr)
    return 1


def _ok(message: str) -> None:
    print(f"OK: {message}")


def _run_offline() -> int:
    """Run the offline OpenRouter test suite (no network, no credential)."""
    print("== BA-49 offline harness ==")
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        *OPENROUTER_TEST_FILES,
    ]
    print(f"$ {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=ROOT)
    if result.returncode == 0:
        print("offline: all OpenRouter acceptance tests passed")
        return 0
    return _fail("offline OpenRouter acceptance tests failed")


def _preflight_checks() -> list[str]:
    """Return a list of problems (empty means live-activation-safe is NOT implied;
    it only means the configuration is structurally valid for a preflight)."""
    config = openrouter_config_from_environment()
    problems: list[str] = []

    if not config.enabled:
        problems.append("FORGE_OPENROUTER_ENABLED is not 'true' (adapter disabled)")
    if not config.api_key.strip():
        problems.append("FORGE_OPENROUTER_API_KEY is not set (no credential)")
    if not config.model.strip():
        problems.append("FORGE_OPENROUTER_MODEL is not set (no explicit model)")
    if config.api_endpoint not in {
        DEFAULT_API_ENDPOINT,
        "https://eu.openrouter.ai/api/v1/chat/completions",
    }:
        problems.append(f"endpoint not allowlisted: {config.api_endpoint}")
    if not config.privacy_approved:
        problems.append("FORGE_OPENROUTER_PRIVACY_APPROVED is not 'true'")
    if not config.evaluation_authorized:
        problems.append("FORGE_OPENROUTER_EVALUATION_AUTHORIZED is not 'true'")

    return problems


def _run_preflight() -> int:
    """Validate live-readiness config without any network call."""
    print("== BA-49 live-preflight (no network) ==")
    config = openrouter_config_from_environment()

    print(f"enabled        = {config.enabled}")
    print(f"api_endpoint   = {config.api_endpoint}")
    print(f"model          = {config.model!r}")
    print(f"api_key_set    = {bool(config.api_key.strip())}")
    print(f"privacy_approved = {config.privacy_approved}")
    print(f"evaluation_authorized = {config.evaluation_authorized}")
    print(f"timeout_seconds = {config.timeout_seconds}")

    problems = _preflight_checks()
    if problems:
        print("preflight: live activation is NOT yet authorized:")
        for p in problems:
            print(f"  - {p}")
        print(
            "\nSet all of FORGE_OPENROUTER_ENABLED=true, FORGE_OPENROUTER_API_KEY, "
            "FORGE_OPENROUTER_MODEL, FORGE_OPENROUTER_PRIVACY_APPROVED=true, "
            "FORGE_OPENROUTER_EVALUATION_AUTHORIZED=true and an allowlisted "
            "FORGE_OPENROUTER_API_ENDPOINT before live use."
        )
        return 1

    _ok("preflight: live-activation preconditions satisfied")
    print(
        "Note: this harness does not make a provider call. A controlled live "
        "evaluation requires separate operator authorization."
    )
    return 0


def _run_controlled_live() -> int:
    """Dry-run readiness confirmation for separately authorized live evaluation."""
    print("== BA-49 controlled-live readiness (dry run, no provider call) ==")

    force = os.getenv(_FORCE_ENV, "").strip() in ("1", "true", "yes")
    print(f"{_FORCE_ENV} = {os.getenv(_FORCE_ENV) or '(unset)'}")

    # Structural preflight first.
    preflight_rc = _run_preflight()
    if preflight_rc != 0:
        return _fail(
            "controlled-live blocked: preflight preconditions not satisfied"
        )

    # Confirm fail-closed behavior: a disabled/misconfigured config raises
    # before any transport call. Use an explicitly disabled config (separate
    # from the preflight config that passed approvals) so no network call is
    # ever attempted by this harness.
    from app.forge.adapters.openrouter import OpenRouterAdapter  # noqa: E402
    from app.forge.providers.llm import LLMRequest  # noqa: E402

    disabled_config = OpenRouterConfig(
        enabled=False,
        api_endpoint=DEFAULT_API_ENDPOINT,
        api_key="",
        model="",
    )
    disabled_adapter = OpenRouterAdapter(disabled_config)  # real client
    try:
        disabled_adapter.generate(
            LLMRequest(prompt="preflight probe"), timeout_seconds=5.0
        )
    except ProviderConfigurationError:
        _ok("controlled-live: adapter fails closed before transport (disabled config, no network call)")
    else:
        return _fail(
            "controlled-live: adapter did not fail closed before transport"
        )

    if not force:
        print(
            "\nControlled-live dry run complete. All preconditions are satisfied "
            "and the adapter fails closed before any transport call.\n"
            "To perform a separately authorized live evaluation, set "
            f"{_FORCE_ENV}=1 and re-run; the harness will still not place a "
            "paid request — it only confirms technical readiness.\n"
        )
        return 0

    # With FORCE_OPENROUTER_FORCE_CONTROLLED_LIVE=1 we confirm readiness but
    # deliberately still do not place a provider call (no paid requests).
    _ok(
        "controlled-live: force override acknowledged; readiness confirmed "
        "(no provider call placed by this harness)"
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="BA-49 OpenRouter preflight harness"
    )
    parser.add_argument(
        "--mode",
        choices=("offline", "preflight", "controlled-live"),
        required=True,
        help="Harness mode: offline (tests), preflight (config validation), "
        "controlled-live (dry-run readiness confirmation).",
    )
    args = parser.parse_args()

    if args.mode == "offline":
        return _run_offline()
    if args.mode == "preflight":
        return _run_preflight()
    if args.mode == "controlled-live":
        return _run_controlled_live()
    return _fail(f"unknown mode: {args.mode}")


if __name__ == "__main__":
    raise SystemExit(main())
