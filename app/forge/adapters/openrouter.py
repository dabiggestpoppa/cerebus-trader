"""Book IV OpenRouter transport adapter.

Implements the frozen Book II `LLMProvider` port over the OpenRouter chat
completions API (`https://openrouter.ai/api/v1/chat/completions`).

Owned by Book IV (Bloc IV.4). This module is deliberately NOT inside
`app.forge.providers` (Book II), which must stay free of HTTP clients and vendor
code. It is constructed and wired by Book IV composition only; the default
provider factory does not know about it, so `provider_llm="openrouter"` remains
fail-closed ("no provider builder") unless Book IV explicitly wires it.

The adapter performs exactly one provider attempt per `generate()` call. It
never retries, never falls back, and never logs credentials, prompts or provider
bodies. Retry/fallback authority belongs exclusively to `GatewayService`.

Cancellation is enforced *before* the transport call. An in-flight synchronous
httpx request cannot be interrupted mid-flight; it is bounded by the caller's
`timeout_seconds` instead. This is the actual cancellation behaviour the
transport provides and is documented as such rather than overclaimed.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

import httpx

from app.forge.providers.doctrine import ProviderHealth
from app.forge.providers.errors import (
    ERROR_BY_CLASS,
    ProviderAuthenticationFailedError,
    ProviderCancelledError,
    ProviderConfigurationError,
    ProviderError,
    ProviderInvalidRequestError,
    ProviderMalformedResponseError,
    ProviderRateLimitedError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    ProviderUnknownError,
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

#: HTTP status classes that OpenRouter reports as rate limited.
_RATE_LIMITED_STATUS = 429

#: HTTP status classes OpenRouter uses for an unknown / unavailable model.
_MODEL_NOT_FOUND_STATUS = 404

#: HTTP status classes OpenRouter uses for permission failure.
_PERMISSION_DENIED_STATUS = 403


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

    def is_configured(self) -> bool:
        """True only when the adapter is enabled and carries the minimum
        required credentials and model. Does not touch the network."""
        return bool(
            self.enabled
            and bool(self.api_key.strip())
            and bool(self.model.strip())
        )


def _optional_int_env(name: str) -> int | None:
    import os

    value = os.getenv(name, "").strip()
    if not value:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def openrouter_config_from_environment() -> OpenRouterConfig:
    """Build adapter configuration from process environment (no secrets logged).

    All values are read from `FORGE_OPENROUTER_*` variables. Missing or empty
    values simply leave the adapter disabled/misconfigured; activation happens
    only in `generate()`.
    """
    import os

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
    )


def build_openrouter_adapter(
    config: OpenRouterConfig,
    *,
    transport: Transport | httpx.BaseTransport | None = None,
    clock: Any = None,
) -> "OpenRouterAdapter":
    """Build an OpenRouterAdapter with an injectable transport.

    `transport` may be an `httpx.BaseTransport`, a callable
    `(httpx.Request) -> httpx.Response` (deterministic tests), or `None` for
    real HTTPS traffic. Construction performs no network call.
    """
    return OpenRouterAdapter(
        config=config, transport=transport, clock=clock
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
    ) -> None:
        self._config = config
        self._clock = clock or SimulatedClock()
        self.calls = 0
        self.last_request: httpx.Request | None = None
        self._last_response_size: int = 0

        if transport is None:
            # Real traffic: HTTPS-only endpoint, redirects disabled so
            # credentials are never forwarded to an arbitrary redirect target.
            self._client = httpx.Client(follow_redirects=False)
            self._transport: Transport | None = None
        elif isinstance(transport, httpx.BaseTransport):
            self._client = httpx.Client(
                transport=transport, follow_redirects=False
            )
            self._transport = None
        else:
            self._client = None
            self._transport = transport

    # ------------------------------------------------------------------
    # LLMProvider port
    # ------------------------------------------------------------------

    def capabilities(self) -> frozenset[str]:
        """Advertise structured output only when the configured model and
        routing policy have established that capability."""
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
        if not bool(self._config.model.strip()):
            return ProviderHealth(
                self.provider_type,
                self.provider_name,
                "unavailable",
                "no model configured",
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

        Fails closed when the adapter is disabled, missing its API key, or
        missing its model: nothing is sent to the provider.
        """
        self.calls += 1
        self._fail_closed_if_not_configured()

        if timeout_seconds <= 0:
            raise ProviderInvalidRequestError(
                "timeout_seconds must be > 0",
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            )

        # Pre-call cancellation. A synchronous httpx request cannot be
        # interrupted mid-flight; it is bounded by `timeout_seconds` instead.
        if cancel is not None and cancel():
            raise ProviderCancelledError(
                "call cancelled by caller",
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            )

        http_request = self._build_request(request, timeout_seconds)
        self.last_request = http_request

        before = self._clock.now()
        try:
            response = self._send(http_request, timeout_seconds)
        except ProviderCancelledError:
            raise
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                _safe_message("timeout"),
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            ) from None
        except httpx.NetworkError as exc:
            # Connection refused, DNS failure, dropped connection, etc.
            raise ProviderUnavailableError(
                _safe_message("unavailable"),
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            ) from None
        except httpx.HTTPError as exc:
            raise ProviderUnknownError(
                _safe_message("unknown"),
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            ) from None

        # Bounded response size.
        body_size = len(response.content)
        self._last_response_size = body_size
        if body_size > MAX_RESPONSE_BYTES:
            raise ProviderUnknownError(
                _safe_message("unknown"),
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            )

        return self._parse_response(response, request)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _fail_closed_if_not_configured(self) -> None:
        if not self._config.is_configured():
            raise ProviderConfigurationError(
                "openrouter adapter is not configured "
                "(disabled, missing api key, or missing model)"
            )

    def _send(self, request: httpx.Request, timeout_seconds: float) -> httpx.Response:
        if self._transport is not None:
            return self._transport(request)
        assert self._client is not None
        return self._client.send(request, timeout=timeout_seconds)

    def _build_request(self, request: LLMRequest, timeout_seconds: float) -> httpx.Request:
        body: dict[str, Any] = {
            "model": request.model or self._config.model,
            "messages": [{"role": "user", "content": request.prompt}],
        }

        if self._config.max_completion_tokens is not None:
            body["max_tokens"] = self._config.max_completion_tokens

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

        headers: dict[str, str] = {
            # Secret travels in the Authorization header only; never in logs or
            # exception text. redacted_summary() never exposes it.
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
        self, response: httpx.Response, request: LLMRequest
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

        content_type = response.headers.get("content-type", "") or ""
        if "application/json" not in content_type.lower():
            raise ProviderMalformedResponseError(
                _safe_message("malformed_response"),
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            )

        try:
            body = response.json()
        except (ValueError, TypeError) as exc:
            raise ProviderMalformedResponseError(
                _safe_message("malformed_response"),
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            ) from None

        if not isinstance(body, dict):
            raise ProviderMalformedResponseError(
                _safe_message("malformed_response"),
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            )

        choices = body.get("choices")
        if not isinstance(choices, list) or len(choices) == 0:
            raise ProviderMalformedResponseError(
                _safe_message("malformed_response"),
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            )

        choice = choices[0]
        if not isinstance(choice, dict):
            raise ProviderMalformedResponseError(
                _safe_message("malformed_response"),
                provider_type=self.provider_type,
                provider_name=self.provider_name,
            )

        message = choice.get("message")
        content: str | None = None
        if isinstance(message, dict):
            content = message.get("content")
        finish_reason = choice.get("finish_reason")
        if not isinstance(finish_reason, str) or not finish_reason:
            finish_reason = "stop"

        structured: Mapping[str, Any] | None = None
        if request.response_schema is not None:
            if not content:
                raise ProviderMalformedResponseError(
                    _safe_message("malformed_response"),
                    provider_type=self.provider_type,
                    provider_name=self.provider_name,
                )
            try:
                parsed = json.loads(content)
            except (ValueError, TypeError):
                raise ProviderMalformedResponseError(
                    _safe_message("malformed_response"),
                    provider_type=self.provider_type,
                    provider_name=self.provider_name,
                )
            if not isinstance(parsed, Mapping):
                raise ProviderMalformedResponseError(
                    _safe_message("malformed_response"),
                    provider_type=self.provider_type,
                    provider_name=self.provider_name,
                )
            structured = parsed

        # Preserve the provider-resolved model identity (not the request model
        # when OpenRouter resolves an alias to a concrete model).
        model = body.get("model")
        if not isinstance(model, str) or not model.strip():
            model = request.model

        usage = body.get("usage")
        if not isinstance(usage, dict):
            usage = {}
        prompt_tokens = _as_int(usage.get("prompt_tokens"), 0)
        completion_tokens = _as_int(usage.get("completion_tokens"), 0)
        total_tokens = usage.get("total_tokens")
        if not isinstance(total_tokens, int) or isinstance(total_tokens, bool):
            total_tokens = prompt_tokens + completion_tokens
        cost_usd = _as_float(usage.get("cost"), 0.0)

        return LLMResponse(
            text=content or "",
            model=model,
            usage=LLMUsage(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                cost_usd=round(cost_usd, 8),
            ),
            structured=structured,
            finish_reason=finish_reason,
        )


def _as_int(value: Any, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return int(value)


def _as_float(value: Any, default: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return float(value)


__all__ = [
    "OPENROUTER_PROVIDER_CONTRACT_V1",
    "DEFAULT_API_ENDPOINT",
    "MAX_RESPONSE_BYTES",
    "OpenRouterConfig",
    "OpenRouterAdapter",
    "build_openrouter_adapter",
    "openrouter_config_from_environment",
]
