"""Book IV OpenRouter transport adapter.

Implements the frozen Book II `LLMProvider` port over the OpenRouter chat
completions API (`https://openrouter.ai/api/v1/chat/completions`).

Owned by Book IV (Bloc IV.4/BA-49). This module is deliberately NOT inside
`app.forge.providers` (Book II) or `app.forge.ask_cerebus` (IV.1-IV.5), which
must stay free of HTTP clients and vendor code. It is constructed and wired by
Book IV composition only.

BA-49 R2 corrections (all fail-closed):

1. Effective HTTPX timeout = min(adapter timeout, caller/gateway allowance).
   httpx 0.28 ``Client.send`` takes no per-call timeout, so the timeout is
   applied on a per-attempt client (``httpx.Timeout``) that is opened and
   closed around the attempt.
2. Actual streamed consumption: ``stream=True``, early ``Content-Length``
   rejection, bounded decoded bytes, response/client closure on every exit
   path, stream-read timeout normalisation and mid-stream cancellation checks.
   The raw body is parsed from the accumulated bytes; the private
   ``response._content`` is never mutated.
3. Approved model/routing: an exact approved model is required, the request
   model may never override it, and unexpected returned model identities are
   rejected unless explicitly approved. OpenRouter provider-routing
   restrictions are sent from an explicit approved routing policy; fallback and
   environmental-proxy behaviour are disabled.
4. Activation: enabled config, API key, explicit approved model, allowlisted
   endpoint, privacy approval, evaluation authorization, pricing revision,
   tokenizer revision, a positive bounded completion-token limit, an explicit
   routing policy and a conservative per-attempt cost reserve. These are
   enforced whenever the adapter is enabled, so an injected transport cannot
   bypass the live-activation boundary.
5. Honest accounting: missing/invalid/negative/NaN/infinite/boolean cost and
   invalid token counts are rejected before a successful ``LLMResponse`` is
   constructed. A genuine reported zero is accepted. A conservative spending
   ledger reserves exposure before every actual attempt and halts further live
   execution when exposure is unknown.
7. Structured-output completeness: truncated finish reasons, error envelopes,
   invalid content and missing required response metadata are rejected.

The adapter performs exactly one provider attempt per ``generate()`` call. It
never retries, never falls back, and never logs credentials, prompts or provider
bodies. Retry/fallback authority belongs exclusively to ``GatewayService``.
"""

from __future__ import annotations

import json
import math
import os
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Callable, NoReturn

import httpx

from app.forge.providers.doctrine import ProviderHealth
from app.forge.providers.errors import (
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

#: Versioned transport contract identifier (BA-48 section 3).
OPENROUTER_PROVIDER_CONTRACT_V1 = "OPENROUTER_PROVIDER_CONTRACT_V1"

#: Default OpenRouter chat completions endpoint (OpenAI-compatible).
DEFAULT_API_ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"

#: Upper bound on a single provider response body (guards against runaway bodies).
MAX_RESPONSE_BYTES = 8 * 1024 * 1024

#: Conservative upper bound on the prompt exposure (tokens) of one serialized
#: request, including the structured-output schema and headers.
#:
#: The previous BA-49 value (512) was a declared assumption: a serialized
#: draft request measures ~3.7-5.2 KB before headers, so 512 did not bound the
#: actual exposure. The bound is now derived from the serialized bytes (a
#: UTF-8 token is never shorter than one byte, so the byte length is a
#: conservative token bound) and every request is measured before transport;
#: a request above this bound is rejected without an outbound attempt.
PROMPT_TOKEN_BOUND = 8192

#: Allowlisted live endpoints. Only these HTTPS endpoints may be used for real
#: traffic; redirects are disabled so credentials never follow a redirect.
_ALLOWED_ENDPOINTS = frozenset(
    {
        "https://openrouter.ai/api/v1/chat/completions",
        "https://eu.openrouter.ai/api/v1/chat/completions",
    }
)

#: Finish reasons that mean the completion was truncated. A structured body
#: that happens to parse at a truncation boundary is still a partial answer.
_TRUNCATING_FINISH_REASONS = frozenset({"length", "content_filter"})

#: HTTP status classes that OpenRouter reports as rate limited.
_RATE_LIMITED_STATUS = 429

#: HTTP status classes OpenRouter uses for an unknown / unavailable model.
_MODEL_NOT_FOUND_STATUS = 404

#: HTTP status classes OpenRouter uses for permission failure.
_PERMISSION_DENIED_STATUS = 403

#: Model identity that may never be used as an approved model.
_UNKNOWN_MODEL = "unknown"


def _safe_message(failure_class: str) -> str:
    """Doctrine-safe error text: never provider payloads or internals."""
    _MESSAGES: dict[str, str] = {
        "timeout": "provider call exceeded timeout",
        "rate_limited": "provider rate limited the request",
        "unavailable": "provider unavailable",
        "invalid_request": "provider rejected invalid request",
        "authentication_failed": "provider authentication failed",
        "upstream_rejected": "provider upstream rejected request",
        "malformed_response": "provider returned malformed output",
        "unknown": "provider call failed",
    }
    return _MESSAGES.get(failure_class, _MESSAGES["unknown"])


# An injectable transport: turns one httpx.Request into one httpx.Response.
Transport = Callable[[httpx.Request], httpx.Response]


def serialized_prompt_bound(request: httpx.Request) -> int:
    """Conservative prompt-token bound for the bytes actually sent.

    UTF-8 encoded tokens are never shorter than one byte, so the byte length
    of the serialized body plus the headers is a valid upper bound on the
    provider prompt exposure. The structured-output schema is part of the body
    and is therefore bounded too.
    """

    body = request.content or b""
    header_bytes = sum(
        len(name.encode("utf-8")) + len(value.encode("utf-8")) + 4
        for name, value in request.headers.items()
    )
    return max(1, len(body) + header_bytes)


@dataclass(frozen=True)
class AttemptPricing:
    """A validated per-1K-token pricing record bound to one approved route.

    The record names the revision and the exact approved model and downstream
    provider it prices. It is the only source of the conservative per-attempt
    reserve; a revision, model or provider mismatch is rejected rather than
    defaulted. An operator-entered reserve string alone never proves a valid
    upper bound.
    """

    revision: str
    input_usd_per_1k: float
    output_usd_per_1k: float
    model: str = ""
    provider: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.revision, str) or not self.revision.strip():
            raise ValueError("pricing revision is required")
        for name in ("input_usd_per_1k", "output_usd_per_1k"):
            value = getattr(self, name)
            if isinstance(value, bool) or not math.isfinite(value):
                raise ValueError(f"{name} must be a finite number")
            if value < 0:
                raise ValueError(f"{name} must be >= 0")

    def reserve_usd(self, prompt_tokens: int, max_completion_tokens: int) -> float:
        if isinstance(prompt_tokens, bool) or prompt_tokens < 0:
            raise ValueError("prompt_tokens bound must be >= 0")
        if isinstance(max_completion_tokens, bool) or max_completion_tokens < 1:
            raise ValueError("max_completion_tokens must be >= 1")
        value = (
            (prompt_tokens / 1000.0) * self.input_usd_per_1k
            + (max_completion_tokens / 1000.0) * self.output_usd_per_1k
        )
        # A verified zero-price route derives an honest zero reserve:
        # the reserve bounds authorized provider expenditure, and a free
        # model authorizes none. Negative or non-finite values are still
        # rejected; zero is never fabricated for a priced route (prices
        # above zero always produce a positive reserve here).
        if not math.isfinite(value) or value < 0:
            raise ValueError("derived reserve must be finite and non-negative")
        return round(value, 8)

    def binds(self, config: "OpenRouterConfig") -> tuple[str, ...]:
        """Problems binding this record to the approved model and route."""

        problems: list[str] = []
        if self.revision != config.pricing_revision:
            problems.append("revision")
        if not self.model or self.model != config.model:
            problems.append("model")
        approved = config.approved_provider_set()
        if not approved:
            problems.append("approved_providers")
        elif self.provider not in approved:
            problems.append("provider")
        return tuple(problems)


#: Narrow, redacted attempt observation record for live-inference diagnostics.
#: Captures enough to diagnose a provider failure without retaining prompts,
#: credentials, reasoning traces or provider error bodies. Missing fields are
#: explicitly recorded as ``None`` or ``0`` rather than inferred.
@dataclass
class AttemptTelemetry:
    """Redacted observation of one provider attempt.

    Fields are populated from the transport response and usage envelope only.
    No raw prompt, credential, provider body or reasoning trace is retained.
    """

    case_id: str | None = None
    attempt_id: str | None = None
    http_status: int | None = None
    provider_generation_id: str | None = None
    requested_model: str | None = None
    returned_model: str | None = None
    returned_provider: str | None = None
    request_exposure_bytes: int | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    reasoning_tokens: int | None = None
    visible_completion_size: int | None = None
    finish_reason: str | None = None
    billing_established: bool = False
    reported_cost_usd: float | None = None
    latency_seconds: float | None = None
    rejection_stage: str | None = None
    failure_reason: str | None = None

    def payload(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "attempt_id": self.attempt_id,
            "http_status": self.http_status,
            "provider_generation_id": self.provider_generation_id,
            "requested_model": self.requested_model,
            "returned_model": self.returned_model,
            "returned_provider": self.returned_provider,
            "request_exposure_bytes": self.request_exposure_bytes,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "visible_completion_size": self.visible_completion_size,
            "finish_reason": self.finish_reason,
            "billing_established": self.billing_established,
            "reported_cost_usd": (
                None if self.reported_cost_usd is None
                else round(self.reported_cost_usd, 8)
            ),
            "latency_seconds": (
                None if self.latency_seconds is None
                else round(self.latency_seconds, 6)
            ),
            "rejection_stage": self.rejection_stage,
            "failure_reason": self.failure_reason,
        }


def _is_unknown_model(model: str) -> bool:
    value = (model or "").strip()
    return not value or value.lower() == _UNKNOWN_MODEL


@dataclass(frozen=True)
class OpenRouterConfig:
    """Book IV OpenRouter adapter configuration.

    Fail-closed: nothing is active unless explicitly enabled and fully
    configured. Credential presence alone does not activate the adapter.
    """

    enabled: bool = False
    api_endpoint: str = DEFAULT_API_ENDPOINT
    api_key: str = field(default="", repr=False)
    model: str = ""
    timeout_seconds: float = 30.0
    max_completion_tokens: int | None = None
    structured_output: bool = False
    pricing_revision: str = ""
    tokenizer_revision: str = ""
    privacy_approved: bool = False
    evaluation_authorized: bool = False
    #: Explicit approved OpenRouter provider-routing policy (the inner
    #: ``"provider"`` object, e.g. ``{"order": ["openai"], "allow_fallbacks":
    #: False}``). Required for live activation.
    routing_policy: Mapping[str, Any] | None = None
    #: Returned model identities explicitly approved in addition to
    #: ``model``. Empty means only ``model`` itself may be returned.
    approved_returned_models: frozenset[str] = frozenset()
    #: Provider identities explicitly approved to serve the response. Empty
    #: means the approved ``routing_policy["order"]`` list is authoritative.
    approved_providers: frozenset[str] = frozenset()
    #: Conservative worst-case cost of one attempt. Required (and positive and
    #: finite) for live activation so exposure is reserved before every attempt.
    max_attempt_cost_usd: float | None = None
    #: Validated pricing record bound to this model and the approved route.
    #: Required for real execution; an injected transport is an isolated
    #: composition. A supplied record that does not bind is rejected.
    pricing: AttemptPricing | None = None
    #: Optional reasoning effort passed through to the provider request.
    #: Set only for a verified model that requires it (observed: this
    #: reasoning model emits no visible content under default reasoning
    #; within the validated completion limit). It changes request shape
    #: only; it never relaxes pricing, routing, or spending safeguards.
    reasoning_effort: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.api_endpoint, str) or not self.api_endpoint.strip():
            raise ValueError("api_endpoint is required")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be > 0")
        if (
            self.max_completion_tokens is not None
            and self.max_completion_tokens < 1
        ):
            raise ValueError("max_completion_tokens must be >= 1")
        if self.routing_policy is not None and not isinstance(
            self.routing_policy, Mapping
        ):
            raise ValueError("routing_policy must be a mapping or None")
        if not math.isfinite(self.timeout_seconds):
            raise ValueError("timeout_seconds must be finite")
        if self.max_attempt_cost_usd is not None:
            if isinstance(self.max_attempt_cost_usd, bool) or not math.isfinite(
                self.max_attempt_cost_usd
            ):
                raise ValueError("max_attempt_cost_usd must be a finite number")
            if self.max_attempt_cost_usd < 0:
                raise ValueError("max_attempt_cost_usd must be >= 0")
        if self.pricing is not None:
            if not isinstance(self.pricing, AttemptPricing):
                raise ValueError("pricing must be a validated pricing record")
            if self.pricing.revision != self.pricing_revision:
                raise ValueError(
                    "pricing revision does not match the configured revision"
                )
            if self.pricing.model != self.model:
                raise ValueError("pricing record does not bind the approved model")
            approved = self.approved_provider_set()
            if approved and self.pricing.provider not in approved:
                raise ValueError(
                    "pricing record does not bind the approved provider"
                )
        if self.reasoning_effort is not None and (
            not isinstance(self.reasoning_effort, str)
            or not self.reasoning_effort.strip()
        ):
            raise ValueError("reasoning_effort must be a non-empty string")

    def is_configured(self) -> bool:
        """True only when enabled with minimum credentials and model.

        Does not touch the network and does not imply live activation (see
        :func:`missing_live_activation_requirements`).
        """
        return bool(
            self.enabled
            and bool(self.api_key.strip())
            and not _is_unknown_model(self.model)
        )

    def approved_returned_model_set(self) -> frozenset[str]:
        approved = {self.model} if self.model else set()
        approved |= set(self.approved_returned_models)
        approved.discard("")
        return frozenset(approved)

    def approved_provider_set(self) -> frozenset[str]:
        """Providers permitted to serve this request (empty == unconstrained).

        Explicit ``approved_providers`` wins; otherwise the approved routing
        policy's ``order`` list is authoritative. An empty result means the
        provider identity cannot be verified and is not rejected here.
        """
        approved = set(self.approved_providers)
        if not approved and isinstance(self.routing_policy, Mapping):
            order = self.routing_policy.get("order")
            if isinstance(order, (list, tuple, set, frozenset)):
                approved.update(str(provider) for provider in order if str(provider))
        return frozenset(approved)


def missing_live_activation_requirements(
    config: OpenRouterConfig, pricing: AttemptPricing | None = None
) -> tuple[str, ...]:
    """Return every unmet live-activation requirement (empty == satisfied).

    This is the single gate shared by the adapter and the preflight harness, so
    preflight and actual execution enforce identical conditions.
    ``pricing`` overrides ``config.pricing`` for the zero-reserve check so the
    preflight harness can evaluate the operator-supplied price variables before
    the pricing record is bound to the config.
    """

    problems: list[str] = []
    if not config.enabled:
        problems.append("enabled")
    if not config.api_key.strip():
        problems.append("api_key")
    if _is_unknown_model(config.model):
        problems.append("model")
    if config.api_endpoint not in _ALLOWED_ENDPOINTS:
        problems.append("endpoint")
    if not config.privacy_approved:
        problems.append("privacy_approved")
    if not config.evaluation_authorized:
        problems.append("evaluation_authorized")
    if not config.pricing_revision.strip():
        problems.append("pricing_revision")
    if not config.tokenizer_revision.strip():
        problems.append("tokenizer_revision")
    if config.max_completion_tokens is None or config.max_completion_tokens < 1:
        problems.append("max_completion_tokens")
    if not config.routing_policy:
        problems.append("routing_policy")
    elif config.routing_policy.get("allow_fallbacks") is not False:
        # Unauthorized provider fallback is prohibited, not merely defaulted off.
        problems.append("routing_policy.allow_fallbacks")
    reserve = config.max_attempt_cost_usd
    if reserve is None or isinstance(reserve, bool) or not math.isfinite(reserve):
        problems.append("max_attempt_cost_usd")
    elif reserve < 0:
        problems.append("max_attempt_cost_usd")
    elif reserve == 0:
        # A zero internal allowance is honest only for a verified zero-price
        # route: the pricing record must bind the route and price both
        # directions at zero. A paid route still requires a positive reserve
        # so exposure is reserved before every attempt.
        schedule = pricing if pricing is not None else config.pricing
        if (
            schedule is None
            or schedule.input_usd_per_1k != 0
            or schedule.output_usd_per_1k != 0
        ):
            problems.append("max_attempt_cost_usd")
    return tuple(problems)


def _optional_int_env(name: str) -> int | None:
    value = os.getenv(name, "").strip()
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _optional_float_env(name: str) -> float | None:
    value = os.getenv(name, "").strip()
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _routing_policy_env(name: str) -> Mapping[str, Any] | None:
    value = os.getenv(name, "").strip()
    if not value:
        return None
    try:
        parsed = json.loads(value)
    except (ValueError, TypeError):
        return None
    return parsed if isinstance(parsed, Mapping) else None


def _approved_models_env(name: str) -> frozenset[str]:
    value = os.getenv(name, "")
    return frozenset(part.strip() for part in value.split(",") if part.strip())


def openrouter_config_from_environment() -> OpenRouterConfig:
    """Build adapter configuration from process environment (no secrets logged).

    All values are read from `FORGE_OPENROUTER_*` variables. Missing or empty
    values simply leave the adapter disabled/misconfigured; activation happens
    only in `generate()`.
    """
    def _env(name: str, default: str = "") -> str:
        return os.getenv(name, default)

    def _bool_env(name: str, default: bool = False) -> bool:
        return _env(name, str(default)).strip().lower() in ("1", "true", "yes")

    def _float_env(name: str, default: float) -> float:
        try:
            return float(_env(name, str(default)))
        except ValueError:
            return default

    return OpenRouterConfig(
        enabled=_bool_env("FORGE_OPENROUTER_ENABLED", False),
        api_endpoint=_env("FORGE_OPENROUTER_API_ENDPOINT", DEFAULT_API_ENDPOINT),
        api_key=_env("FORGE_OPENROUTER_API_KEY", ""),
        model=_env("FORGE_OPENROUTER_MODEL", ""),
        timeout_seconds=_float_env("FORGE_OPENROUTER_TIMEOUT_SECONDS", 30.0),
        max_completion_tokens=_optional_int_env("FORGE_OPENROUTER_MAX_COMPLETION_TOKENS"),
        structured_output=_bool_env("FORGE_OPENROUTER_STRUCTURED_OUTPUT", False),
        pricing_revision=_env("FORGE_OPENROUTER_PRICING_REVISION", ""),
        tokenizer_revision=_env("FORGE_OPENROUTER_TOKENIZER_REVISION", ""),
        privacy_approved=_bool_env("FORGE_OPENROUTER_PRIVACY_APPROVED", False),
        evaluation_authorized=_bool_env(
            "FORGE_OPENROUTER_EVALUATION_AUTHORIZED", False
        ),
        routing_policy=_routing_policy_env("FORGE_OPENROUTER_ROUTING_POLICY"),
        approved_returned_models=_approved_models_env(
            "FORGE_OPENROUTER_APPROVED_RETURNED_MODELS"
        ),
        max_attempt_cost_usd=_optional_float_env(
            "FORGE_OPENROUTER_MAX_ATTEMPT_COST_USD"
        ),
        reasoning_effort=_env("FORGE_OPENROUTER_REASONING_EFFORT") or None,
    )


@dataclass
class SpendingLedger:
    """Conservative spending ledger for actual (live) provider attempts.

    Book IV accounting. Exposure is reserved *before* every attempt and the
    reservation is retained when an attempt fails, because a failed provider
    attempt may still have incurred charges. Unknown exposure halts further
    live execution. This never feeds a negative value into ``LLMUsage``.
    """

    max_total_usd: float
    max_attempts: int
    max_attempts_per_case: int = 1
    reserved_usd: float = 0.0
    spent_usd: float = 0.0
    reported_cost_usd: float = 0.0
    attempts: int = 0
    halted: bool = False
    halt_reason: str = ""
    events: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if isinstance(self.max_total_usd, bool) or not math.isfinite(
            self.max_total_usd
        ):
            raise ValueError("max_total_usd must be a finite number")
        if self.max_total_usd < 0:
            raise ValueError("max_total_usd must be >= 0")
        if isinstance(self.max_attempts, bool) or self.max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        if isinstance(self.max_attempts_per_case, bool) or self.max_attempts_per_case < 1:
            raise ValueError("max_attempts_per_case must be >= 1")

    def can_reserve(self, reserve_usd: float | None) -> tuple[bool, str]:
        if self.halted:
            return False, f"ledger halted: {self.halt_reason}"
        if self.attempts >= self.max_attempts:
            return False, "aggregate attempt cap reached"
        if reserve_usd is None:
            return False, "unknown billing exposure"
        if isinstance(reserve_usd, bool) or not math.isfinite(reserve_usd):
            return False, "invalid conservative reserve"
        if reserve_usd < 0:
            return False, "invalid conservative reserve"
        if self.spent_usd + self.reserved_usd + reserve_usd > self.max_total_usd + 1e-9:
            return False, "conservative spending reserve would exceed the budget"
        return True, ""

    def reserve(self, reserve_usd: float) -> None:
        self.attempts += 1
        self.reserved_usd += reserve_usd
        self.events.append(
            {
                "event": "reserve",
                "attempt": self.attempts,
                "reserve_usd": round(reserve_usd, 8),
                "reserved_usd": round(self.reserved_usd, 8),
            }
        )

    def settle_success(
        self,
        reserve_usd: float,
        actual_cost_usd: float,
        *,
        zero_cost_route: bool = False,
        raw_cost_usd: float | None = None,
    ) -> None:
        # The zero-expenditure prohibition is evaluated against the RAW
        # reported cost before 8-decimal rounding can collapse a sub-tolerance
        # positive charge to observed zero. A verified zero-cost route may not
        # report ANY positive charge, however small.
        charge = raw_cost_usd if raw_cost_usd is not None else actual_cost_usd
        self.reserved_usd -= reserve_usd
        exposure = max(reserve_usd, actual_cost_usd)
        self.spent_usd += exposure
        self.reported_cost_usd += actual_cost_usd
        overrun = actual_cost_usd - reserve_usd > 1e-9
        if zero_cost_route and charge > 0:
            # Zero-expenditure prohibition: a positive charge on a free route
            # is prohibited even when it is below the rounding/tolerance floor.
            overrun = True
        self.events.append(
            {
                "event": "settle_success",
                "attempt": self.attempts,
                "reserve_usd": round(reserve_usd, 8),
                "reported_cost_usd": round(actual_cost_usd, 8),
                "raw_reported_cost_usd": round(charge, 12),
                "exposure_usd": round(exposure, 8),
            }
        )
        # Reserve overrun means the pricing-derived reserve was not
        # conservative: no further outbound attempt may be made.
        if overrun:
            if zero_cost_route and charge > 0:
                self.halt("prohibited positive charge on a zero-cost route")
            else:
                self.halt("reported cost exceeded the conservative reserve")
        elif self.spent_usd - self.max_total_usd > 1e-9:
            self.halt("spending exceeded the finite budget")

    def settle_failure(self, reserve_usd: float) -> None:
        self.reserved_usd -= reserve_usd
        # A failed attempt may still be charged: retain the conservative
        # exposure rather than releasing it.
        self.spent_usd += reserve_usd
        self.events.append(
            {
                "event": "settle_failure",
                "attempt": self.attempts,
                "reserve_usd": round(reserve_usd, 8),
                "exposure_usd": round(reserve_usd, 8),
            }
        )
        if self.spent_usd - self.max_total_usd > 1e-9:
            self.halt("failure exposure exceeded the finite budget")

    def halt(self, reason: str) -> None:
        self.halted = True
        self.halt_reason = reason
        self.events.append({"event": "halt", "reason": reason})

    def payload(self) -> dict[str, Any]:
        return {
            "max_total_usd": round(self.max_total_usd, 8),
            "max_attempts": self.max_attempts,
            "max_attempts_per_case": self.max_attempts_per_case,
            "attempts": self.attempts,
            "reserved_usd": round(self.reserved_usd, 8),
            "spent_usd": round(self.spent_usd, 8),
            "reported_cost_usd": round(self.reported_cost_usd, 8),
            "halted": self.halted,
            "halt_reason": self.halt_reason,
            "events": list(self.events),
        }


class UnknownBillingExposure(ProviderMalformedResponseError):
    """Provider accounting is missing or untrustworthy.

    Book IV treats this as *unknown billing*: the spending ledger halts
    immediately so no further outbound attempt can be made. It is a
    ``ProviderMalformedResponseError`` for the gateway's refusal mapping.
    """


def build_openrouter_adapter(
    config: OpenRouterConfig,
    *,
    transport: Transport | httpx.BaseTransport | None = None,
    clock: Any = None,
    ledger: SpendingLedger | None = None,
) -> "OpenRouterAdapter":
    """Build an OpenRouterAdapter with an injectable transport.

    `transport` may be an `httpx.BaseTransport`, a callable
    `(httpx.Request) -> httpx.Response` (deterministic tests), or `None` for
    real HTTPS traffic. Construction performs no network call.
    """
    return OpenRouterAdapter(
        config=config, transport=transport, clock=clock, ledger=ledger
    )


class OpenRouterAdapter:
    """Concrete OpenRouter transport adapter implementing the LLMProvider port.

    One provider attempt per `generate()`. Never retries. Never logs credentials,
    prompts or provider bodies. Health is pure (no network).
    """

    provider_type = "llm"
    provider_name = "openrouter"

    def __init__(
        self,
        config: OpenRouterConfig,
        *,
        transport: Transport | httpx.BaseTransport | None = None,
        clock: Any = None,
        ledger: SpendingLedger | None = None,
    ) -> None:
        self._config = config
        # Real (monotonic) clock for live latency accounting. SimulatedClock
        # remains injectable for tests but is not used to measure real traffic.
        self._clock = clock or SimulatedClock()
        self._ledger = ledger
        self.calls = 0
        # Redacted request summary only: method + URL + headers with the
        # Authorization header stripped. Never the raw request, never the key.
        self.last_request: dict[str, object] | None = None
        self._last_response_size: int = 0
        self._latency_seconds: float = 0.0
        self._last_effective_timeout: float = 0.0
        self.transport_calls: int = 0
        # Redacted attempt telemetry for the most recent generate() call.
        # Populated after every attempt (success or failure) so callers can
        # diagnose failures without raw provider bodies.
        self.last_attempt_telemetry: AttemptTelemetry | None = None

        if transport is None:
            # Real traffic: an HTTPS-only endpoint client is created per attempt
            # so the effective timeout bounds each call.
            self._callable: Transport | None = None
            self._base_transport: httpx.BaseTransport | None = None
            self._live = True
        elif isinstance(transport, httpx.BaseTransport):
            self._callable = None
            self._base_transport = transport
            self._live = False
        else:
            self._callable = transport
            self._base_transport = None
            self._live = False

    # ------------------------------------------------------------------
    # LLMProvider port
    # ------------------------------------------------------------------

    def capabilities(self) -> frozenset[str]:
        """Advertise structured output only when configured to negotiate it."""
        if self._config.structured_output:
            return frozenset({CAPABILITY_STRUCTURED_OUTPUT})
        return frozenset()

    def health(self) -> ProviderHealth:
        """Pure health answer; never a network call."""
        if not self._config.enabled:
            return ProviderHealth(
                self.provider_type,
                self.provider_name,
                "unavailable",
                "adapter disabled",
            )
        if not bool(self._config.api_key.strip()):
            return ProviderHealth(
                self.provider_type,
                self.provider_name,
                "unavailable",
                "no api key configured",
            )
        if _is_unknown_model(self._config.model):
            return ProviderHealth(
                self.provider_type,
                self.provider_name,
                "unavailable",
                "no approved model configured",
            )
        return ProviderHealth(
            self.provider_type,
            self.provider_name,
            "healthy",
            "configured; no network probed",
        )

    def generate(
        self,
        request: LLMRequest,
        *,
        timeout_seconds: float,
        cancel: Any = None,
    ) -> LLMResponse:
        """One completion attempt. Never retries, never swallows failures.

        Fails closed when disabled, missing credentials/model, or when any live
        activation requirement is unmet — regardless of transport, so an
        injected transport cannot bypass the live-activation boundary.
        """
        self.calls += 1
        self._billing_established = False
        # Raw provider-reported cost before 8-decimal rounding. Kept on the
        # adapter so the frozen LLMUsage contract is not extended: the
        # zero-expenditure prohibition must still see a sub-tolerance positive
        # charge that rounding would otherwise collapse to observed zero.
        self._raw_reported_cost_usd: float | None = None
        self._fail_closed_if_not_configured()
        missing = missing_live_activation_requirements(self._config)
        if missing:
            raise ProviderConfigurationError(
                "live activation requirements not satisfied: " + ", ".join(missing)
            )

        # Real execution requires a spending ledger. An injected transport is
        # an isolated test/offline composition and may run without one.
        if self._live and self._ledger is None:
            raise ProviderConfigurationError(
                "real execution requires a spending ledger"
            )
        # Real execution also requires a validated pricing record: exposure
        # cannot be bounded from an unvalidated operator-supplied value.
        if self._live and self._config.pricing is None:
            raise ProviderConfigurationError(
                "real execution requires validated pricing"
            )

        if timeout_seconds <= 0:
            raise ProviderInvalidRequestError(
                "timeout_seconds must be > 0",
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            )

        # Pre-call cancellation.
        if cancel is not None and cancel():
            raise ProviderCancelledError(
                "call cancelled by caller",
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            )

        # Build the serialized request first (no network). The exposure that
        # would actually be sent -- including the structured-output schema and
        # headers -- is bounded and checked against the approved reserve.
        http_request = self._build_request(request, timeout_seconds)
        exposure_bound = serialized_prompt_bound(http_request)
        if exposure_bound > PROMPT_TOKEN_BOUND:
            raise ProviderConfigurationError(
                "serialized request exposure exceeds the validated prompt "
                f"token bound ({exposure_bound} > {PROMPT_TOKEN_BOUND})"
            )
        pricing = self._config.pricing
        if pricing is not None:
            binding = pricing.binds(self._config)
            if binding:
                raise ProviderConfigurationError(
                    "pricing record does not bind the approved route: "
                    + ", ".join(binding)
                )
            required_reserve = pricing.reserve_usd(
                exposure_bound, self._config.max_completion_tokens or 0
            )
            configured_reserve = self._config.max_attempt_cost_usd
            if (
                configured_reserve is None
                or configured_reserve + 1e-12 < required_reserve
            ):
                raise ProviderConfigurationError(
                    "reserved exposure does not cover the serialized request "
                    f"bound (${required_reserve:.8f})"
                )

        # Conservative spending reservation before the actual attempt.
        reserve_usd: float | None = None
        if self._ledger is not None:
            reserve_usd = self._config.max_attempt_cost_usd
            ok, reason = self._ledger.can_reserve(reserve_usd)
            if not ok:
                self._ledger.halt(reason)
                raise ProviderConfigurationError(
                    "live execution halted before provider call: " + reason
                )
            self._ledger.reserve(reserve_usd)  # type: ignore[arg-type]

        # Redacted attempt telemetry: populated from request/response
        # metadata only — never prompts, credentials or provider bodies.
        telemetry = AttemptTelemetry(
            requested_model=self._config.model,
            request_exposure_bytes=exposure_bound,
            latency_seconds=self._latency_seconds,
        )
        # Attach before parsing so _parse_response can enrich the attempt
        # observation with the returned provider identity, generation id and
        # reported reasoning tokens even when the completion is later refused.
        self.last_attempt_telemetry = telemetry

        try:
            # Redacted summary only: never retain the raw request or its
            # Authorization header.
            self.last_request = {
                "method": http_request.method,
                "url": str(http_request.url),
                "headers": {
                    name: ("REDACTED" if name.lower() == "authorization" else value)
                    for name, value in http_request.headers.items()
                },
            }

            # The effective timeout is the minimum of the adapter's configured
            # timeout and the caller/gateway allowance (which already includes
            # the remaining evaluation deadline).
            effective_timeout = min(self._config.timeout_seconds, timeout_seconds)
            self._last_effective_timeout = effective_timeout

            before = time.monotonic()
            try:
                response, raw_body = self._send(http_request, effective_timeout, cancel)
            except ProviderCancelledError:
                self._latency_seconds = time.monotonic() - before
                raise
            except httpx.TimeoutException:
                self._latency_seconds = time.monotonic() - before
                raise ProviderTimeoutError(
                    _safe_message("timeout"),
                    provider_type=self.provider_type,
                    provider_name=self.provider_name,
                ) from None
            except httpx.NetworkError:
                self._latency_seconds = time.monotonic() - before
                raise ProviderUnavailableError(
                    _safe_message("unavailable"),
                    provider_type=self.provider_type,
                    provider_name=self.provider_name,
                ) from None
            except httpx.HTTPError:
                self._latency_seconds = time.monotonic() - before
                raise ProviderUnknownError(
                    _safe_message("unknown"),
                    provider_type=self.provider_type,
                    provider_name=self.provider_name,
                ) from None

            self._latency_seconds = time.monotonic() - before

            # Post-transport cancellation: never publish a cancelled result.
            if cancel is not None and cancel():
                raise ProviderCancelledError(
                    "call cancelled after provider response",
                    provider_type=self.provider_type,
                    provider_name=self.provider_name,
                )

            result = self._parse_response(response, request, raw_body)
        except BaseException as exc:
            if self._ledger is not None and reserve_usd is not None:
                self._ledger.settle_failure(reserve_usd)
                # An outbound attempt that leaves no established billing
                # metadata (invalid/absent usage, oversized or malformed body,
                # timeout, cancellation, unapproved provider or model) has
                # unresolved exposure: preserve the known reserve and halt
                # every subsequent outbound attempt.
                if isinstance(exc, UnknownBillingExposure) or not (
                    self._billing_established
                ):
                    self._ledger.halt(
                        "unresolved billing exposure (unknown billing) after "
                        "a provider attempt"
                    )
            # Record failure telemetry before re-raising.
            stage = ""
            if isinstance(exc, ProviderConfigurationError):
                stage = "preflight"
            elif isinstance(exc, ProviderTimeoutError):
                stage = "transport"
            elif isinstance(exc, ProviderUnavailableError):
                stage = "transport"
            elif isinstance(exc, ProviderUnknownError):
                stage = "transport"
            elif isinstance(exc, ProviderRateLimitedError):
                stage = "transport"
            elif isinstance(exc, ProviderAuthenticationFailedError):
                stage = "transport"
            elif isinstance(exc, ProviderUpstreamRejectedError):
                stage = "transport"
            elif isinstance(exc, ProviderMalformedResponseError):
                stage = "parse"
            elif isinstance(exc, ProviderCancelledError):
                stage = "cancelled"
            telemetry.rejection_stage = stage or "unknown"
            telemetry.failure_reason = _safe_message(
                getattr(exc, "failure_class", "unknown") or "unknown"
            )
            telemetry.latency_seconds = self._latency_seconds
            self.last_attempt_telemetry = telemetry
            raise

        if self._ledger is not None and reserve_usd is not None:
            self._ledger.settle_success(
                reserve_usd,
                result.usage.cost_usd,
                zero_cost_route=(reserve_usd == 0),
                raw_cost_usd=self._raw_reported_cost_usd,
            )
            if self._ledger.halted:
                # Preserve established billing but do not publish a successful
                # answer following a prohibited charge or a reserve overrun.
                # The refused draft is routed to a governed refusal by the
                # gateway; no answer text leaves this adapter.
                telemetry.http_status = response.status_code
                telemetry.latency_seconds = self._latency_seconds
                telemetry.billing_established = self._billing_established
                telemetry.reported_cost_usd = self._raw_reported_cost_usd
                telemetry.prompt_tokens = result.usage.prompt_tokens
                telemetry.completion_tokens = result.usage.completion_tokens
                telemetry.finish_reason = result.finish_reason
                telemetry.visible_completion_size = len(result.text or "")
                telemetry.rejection_stage = "settle"
                telemetry.failure_reason = self._ledger.halt_reason
                self.last_attempt_telemetry = telemetry
                return LLMResponse(
                    text="",
                    model=result.model,
                    usage=result.usage,
                    structured=None,
                    finish_reason=result.finish_reason,
                )

        # Record successful-attempt telemetry from the parsed response.
        # Use the raw reported cost (pre-rounding) so a sub-tolerance positive
        # charge on a zero-cost route is distinguishable from observed zero.
        telemetry.http_status = response.status_code
        telemetry.latency_seconds = self._latency_seconds
        telemetry.billing_established = self._billing_established
        telemetry.reported_cost_usd = self._raw_reported_cost_usd
        telemetry.prompt_tokens = result.usage.prompt_tokens
        telemetry.completion_tokens = result.usage.completion_tokens
        telemetry.finish_reason = result.finish_reason
        telemetry.visible_completion_size = len(result.text or "")
        self.last_attempt_telemetry = telemetry
        return result

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _fail_closed_if_not_configured(self) -> None:
        if not self._config.is_configured():
            raise ProviderConfigurationError(
                "openrouter adapter is not configured "
                "(disabled, missing api key, or missing approved model)"
            )

    def _send(
        self, request: httpx.Request, timeout_seconds: float, cancel: Any
    ) -> tuple[httpx.Response, bytes]:
        if self._callable is not None:
            response = self._callable(request)
            self.transport_calls += 1
            return response, self._consume_body(response, cancel)

        # Real or injected BaseTransport: open a per-attempt client so the
        # effective timeout bounds this exact call. trust_env=False disables
        # environmental proxy behaviour; redirects are never followed.
        client = httpx.Client(
            transport=self._base_transport,
            timeout=httpx.Timeout(timeout_seconds),
            follow_redirects=False,
            trust_env=False,
        )
        try:
            response = client.send(request, stream=True)
            self.transport_calls += 1
            return response, self._consume_body(response, cancel)
        finally:
            client.close()

    def _consume_body(self, response: httpx.Response, cancel: Any) -> bytes:
        """Stream the body, bounding decoded bytes and closing on every path."""
        try:
            declared = response.headers.get("content-length")
            if declared is not None:
                try:
                    declared_size = int(declared)
                except (TypeError, ValueError):
                    declared_size = None
                if declared_size is not None and declared_size > MAX_RESPONSE_BYTES:
                    raise ProviderUnknownError(
                        _safe_message("unknown"),
                        provider_type=self.provider_type,
                        provider_name=self.provider_name,
                    )

            chunks: list[bytes] = []
            total = 0
            for chunk in response.iter_bytes():
                if cancel is not None and cancel():
                    raise ProviderCancelledError(
                        "call cancelled while streaming response",
                        provider_type=self.provider_type,
                        provider_name=self.provider_name,
                    )
                total += len(chunk)
                if total > MAX_RESPONSE_BYTES:
                    raise ProviderUnknownError(
                        _safe_message("unknown"),
                        provider_type=self.provider_type,
                        provider_name=self.provider_name,
                    )
                chunks.append(chunk)
            self._last_response_size = total
            return b"".join(chunks)
        finally:
            response.close()

    def _build_request(self, request: LLMRequest, timeout_seconds: float) -> httpx.Request:
        # Endpoint restriction: only allowlisted HTTPS endpoints may be used.
        if self._config.api_endpoint not in _ALLOWED_ENDPOINTS:
            raise ProviderConfigurationError(
                "openrouter endpoint is not allowlisted for live traffic: "
                + self._config.api_endpoint
            )

        # Exact approved model: the request may never override it.
        approved_model = self._config.model
        if _is_unknown_model(approved_model):
            raise ProviderConfigurationError(
                "openrouter approved model is not set (or is 'unknown')"
            )
        requested_model = request.model
        if requested_model and not _is_unknown_model(requested_model):
            if requested_model != approved_model:
                raise ProviderInvalidRequestError(
                    "request model is not the approved model",
                    provider_type=self.provider_type,
                    provider_name=self.provider_name,
                )

        body: dict[str, Any] = {
            "model": approved_model,
            "messages": [{"role": "user", "content": request.prompt}],
        }

        if self._config.max_completion_tokens is not None:
            body["max_tokens"] = self._config.max_completion_tokens

        if self._config.reasoning_effort:
            # BA-50 compatibility correction: this verified reasoning model
            # emits no visible content under default reasoning, so the
            # operator-approved reasoning effort is passed through. Opt-in
            # per environment; never set for paid models as a safeguard
            # relaxation.
            body["reasoning"] = {"effort": self._config.reasoning_effort}

        if request.response_schema is not None:
            if not self._config.structured_output:
                raise ProviderInvalidRequestError(
                    "structured output capability not available",
                    provider_type=self.provider_type,
                    provider_name=self.provider_name,
                )
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "ask_cerebus_draft_v1",
                    "schema": dict(request.response_schema),
                    "strict": True,
                },
            }

        # Actual OpenRouter provider-routing restriction. Fallback is disabled
        # unless the approved policy explicitly allows it.
        if self._config.routing_policy:
            routing = dict(self._config.routing_policy)
            # Unauthorized provider fallback is prohibited outright; a policy
            # that permits it never reaches this point (activation gate).
            routing["allow_fallbacks"] = False
            body["provider"] = routing

        headers: dict[str, str] = {
            # Secret travels in the Authorization header only; never in logs or
            # exception text. last_request redacts it.
            "Authorization": f"Bearer {self._config.api_key}",
            "Content-Type": "application/json",
            # Optional, credential-free attribution (OpenRouter leaderboards).
            "HTTP-Referer": "https://cerebus-trader.local",
            "X-OpenRouter-Title": "CEREBUS Ask Gateway",
        }

        return httpx.Request(
            "POST",
            self._config.api_endpoint,
            content=json.dumps(body).encode("utf-8"),
            headers=headers,
        )

    def _retry_after_seconds(self, response: httpx.Response) -> float | None:
        for name in ("retry-after", "Retry-After"):
            value = response.headers.get(name)
            if value:
                try:
                    return float(value)
                except ValueError:
                    # HTTP-date form: cannot bound safely; treat as absent.
                    return None
        return None

    def _parse_response(
        self, response: httpx.Response, request: LLMRequest, raw_body: bytes
    ) -> LLMResponse:
        status = response.status_code

        if status == _RATE_LIMITED_STATUS:
            raise ProviderRateLimitedError(
                _safe_message("rate_limited"),
                provider_type=self.provider_type,
                provider_name=self.provider_name,
                retry_after_seconds=self._retry_after_seconds(response),
            )
        if status == 401:
            raise ProviderAuthenticationFailedError(
                _safe_message("authentication_failed"),
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            )
        if status == _PERMISSION_DENIED_STATUS:
            raise ProviderUpstreamRejectedError(
                _safe_message("upstream_rejected"),
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            )
        if status in (400, 422):
            raise ProviderInvalidRequestError(
                _safe_message("invalid_request"),
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            )
        if status == _MODEL_NOT_FOUND_STATUS:
            raise ProviderUpstreamRejectedError(
                _safe_message("upstream_rejected"),
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            )
        if 500 <= status < 600:
            raise ProviderUnavailableError(
                _safe_message("unavailable"),
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            )
        if status >= 400:
            raise ProviderUnknownError(
                _safe_message("unknown"),
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            )

        telemetry = self.last_attempt_telemetry

        # A. Envelope validity: content type, JSON, object shape, error
        # envelopes, choices and message. These checks say nothing about the
        # completion itself.
        content_type = response.headers.get("content-type", "") or ""
        if "application/json" not in content_type.lower():
            self._malformed()

        try:
            body = json.loads(raw_body.decode("utf-8"))
        except (ValueError, TypeError, UnicodeDecodeError):
            self._malformed()

        if not isinstance(body, dict):
            self._malformed()

        # OpenRouter error envelopes must never be read as a completion.
        if "error" in body and not body.get("choices"):
            self._malformed()

        choices = body.get("choices")
        if not isinstance(choices, list) or len(choices) == 0:
            self._malformed()

        choice = choices[0]
        if not isinstance(choice, dict):
            self._malformed()

        message = choice.get("message")
        content: str | None = None
        if isinstance(message, dict):
            content = message.get("content")
            if content is not None and not isinstance(content, str):
                self._malformed()

        # Provider-resolved generation identity (envelope evidence).
        if telemetry is not None:
            generation_id = body.get("id")
            telemetry.provider_generation_id = (
                generation_id if isinstance(generation_id, str) else None
            )

        # B. Route identity: the provider-resolved model and downstream
        # provider must be the approved route. This is established before any
        # completion or billing judgement about this specific response.
        model = body.get("model")
        if not isinstance(model, str) or not model.strip():
            self._malformed()
        if model not in self._config.approved_returned_model_set():
            raise ProviderUnknownError(
                "provider returned an unapproved model identity",
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            )
        if telemetry is not None:
            telemetry.returned_model = model

        approved_providers = self._config.approved_provider_set()
        if not approved_providers:
            raise ProviderConfigurationError(
                "no approved downstream route is declared"
            )
        returned_provider = body.get("provider")
        if not isinstance(returned_provider, str) or not returned_provider.strip():
            raise ProviderUnknownError(
                "provider returned no downstream route identity",
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            )
        # Provider identity is matched case-insensitively: the upstream may
        # return the provider name with different casing than the routing
        # slug (observed: route slug "nvidia", response identity "Nvidia").
        # A returned identity outside the approved route remains an
        # unauthorized fallback and is never silently attributed to it.
        approved = {str(provider).lower() for provider in approved_providers}
        if returned_provider.lower() not in approved:
            raise ProviderUnknownError(
                "provider fallback to an unapproved provider",
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            )
        if telemetry is not None:
            telemetry.returned_provider = returned_provider

        # C. Billing validity is established *before* completion validity (D)
        # and draft validity (E). A malformed completion must not invalidate
        # otherwise independently established billing evidence. If billing
        # cannot be established, _parse_usage raises UnknownBillingExposure and
        # the ledger halts as before.
        usage = self._parse_usage(body.get("usage"))
        self._billing_established = True

        # Reasoning tokens are reported separately from completion tokens; a
        # missing or invalid reasoning count is recorded as unavailable, never
        # inferred.
        if telemetry is not None:
            raw_usage = body.get("usage")
            if isinstance(raw_usage, Mapping):
                reasoning = _token_count(raw_usage.get("reasoning_tokens"))
                if reasoning is not None:
                    telemetry.reasoning_tokens = reasoning

        # D. Completion content validity: a truncated finish reason, null
        # content, or invalid structured JSON refuses the completion but does
        # NOT reclassify the attempt as unknown billing. The gateway maps
        # structured=None to a governed refusal; billing stays settled.
        # A missing finish reason is never upgraded to "stop".
        finish_reason = choice.get("finish_reason")
        if not isinstance(finish_reason, str) or not finish_reason:
            self._malformed()

        content_refused = False
        if finish_reason in _TRUNCATING_FINISH_REASONS:
            content_refused = True

        # E. Structured draft validity: invalid or missing JSON content
        # refuses the draft without invalidating established billing.
        structured: Mapping[str, Any] | None = None
        if request.response_schema is not None:
            if content_refused:
                structured = None
            elif not content:
                structured = None
            else:
                try:
                    parsed = json.loads(content)
                except (ValueError, TypeError):
                    parsed = None
                if isinstance(parsed, Mapping):
                    structured = parsed
                else:
                    structured = None

        return LLMResponse(
            text="" if content_refused else (content or ""),
            model=model,
            usage=usage,
            structured=structured,
            finish_reason=finish_reason,
        )

    def _parse_usage(self, usage: Any) -> LLMUsage:
        """Validate provider accounting, never fabricating or negating cost.

        Missing or untrustworthy accounting is *unknown billing*: the ledger
        halts immediately so no further outbound attempt can be made.
        """
        if not isinstance(usage, Mapping):
            self._unknown_billing()

        prompt_tokens = _token_count(usage.get("prompt_tokens"))
        if prompt_tokens is None:
            self._unknown_billing()
        completion_tokens = _token_count(usage.get("completion_tokens"))
        if completion_tokens is None:
            self._unknown_billing()

        raw_total = usage.get("total_tokens")
        if raw_total is None:
            total_tokens = prompt_tokens + completion_tokens
        else:
            total_tokens = _token_count(raw_total)
            if total_tokens is None:
                self._unknown_billing()
            if total_tokens != prompt_tokens + completion_tokens:
                self._unknown_billing()

        cost = usage.get("cost")
        if cost is None or isinstance(cost, bool) or not isinstance(cost, (int, float)):
            self._unknown_billing()
        cost_value = float(cost)
        if not math.isfinite(cost_value) or cost_value < 0:
            self._unknown_billing()

        # The frozen LLMUsage cost field is the rounded display value; the raw
        # charge is retained on the adapter for the prohibition comparison.
        self._raw_reported_cost_usd = cost_value
        return LLMUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            cost_usd=round(cost_value, 8),
        )

    def _malformed(self) -> None:
        raise ProviderMalformedResponseError(
            _safe_message("malformed_response"),
            provider_type=self.provider_type,
            provider_name=self.provider_name,
        )

    def _unknown_billing(self) -> NoReturn:
        raise UnknownBillingExposure(
            "provider accounting is missing or invalid",
            provider_type=self.provider_type,
            provider_name=self.provider_name,
        )


def _token_count(value: Any) -> int | None:
    """A valid non-negative integer token count, or None."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < 0:
        return None
    return value


__all__ = [
    "OPENROUTER_PROVIDER_CONTRACT_V1",
    "DEFAULT_API_ENDPOINT",
    "MAX_RESPONSE_BYTES",
    "PROMPT_TOKEN_BOUND",
    "AttemptPricing",
    "AttemptTelemetry",
    "serialized_prompt_bound",
    "SpendingLedger",
    "UnknownBillingExposure",
    "OpenRouterConfig",
    "OpenRouterAdapter",
    "build_openrouter_adapter",
    "openrouter_config_from_environment",
    "missing_live_activation_requirements",
]
