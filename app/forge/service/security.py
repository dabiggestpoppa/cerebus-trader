"""Deployment security controls (BA-55 §14, BA-56 §8).

Installs bounded, explicit controls on the existing application:

* admission control for legacy Signal Guard surfaces in a private profile —
  ``/webhook``, ``/state``, ``/logs``, ``/reconcile`` and ``/screenshot`` are
  refused with 404 when the profile does not admit them, including trailing
  slash and method variants.  Nothing is deleted; the Development profile
  keeps them exactly as before.
* a request body bound enforced on the ACTUAL received body (chunked or
  missing Content-Length included), a bounded per-client query rate, and safe
  HTTP error envelopes.
* security headers, a Content-Security-Policy for the browser application,
  and no-store caching for protected responses.
* credential redaction in error paths: responses carry no exception text.

The middleware is installed at import time (before the application starts,
when middleware may still be added).  Body and rate settings are resolved
lazily: either an explicit ``settings`` argument (tests) or the composition's
profile-driven settings on each request (application startup).

Every control is configuration-driven so the Development behaviour the existing
test suite exercises is unchanged unless a private profile enables the rules.
"""

from __future__ import annotations

import time
import threading
from collections import deque
from typing import Any, Callable

from fastapi import Request
from fastapi.responses import JSONResponse

__all__ = [
    "LEGACY_SURFACES",
    "DEFAULT_MAX_BODY_BYTES",
    "SecuritySettings",
    "install_security",
    "install_error_envelopes",
]

#: Legacy Signal Guard surfaces that a private CEREBUS profile does not expose.
LEGACY_SURFACES: frozenset[str] = frozenset(
    {"/webhook", "/state", "/logs", "/reconcile", "/screenshot"}
)

DEFAULT_MAX_BODY_BYTES = 1_048_576  # 1 MiB

#: Default trusted ingress: nothing.  X-Forwarded-For is never honored unless
#: the operator explicitly lists the ingress proxy's client address.
DEFAULT_TRUSTED_PROXIES: frozenset[str] = frozenset()

_CSP_FRONTEND = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; font-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)
_CSP_API = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"


def _default_security_settings() -> "SecuritySettings":
    """Fail-closed defaults used before the composition exists."""
    return SecuritySettings()


class SecuritySettings:
    """Bounded configuration for one installation."""

    def __init__(
        self,
        *,
        max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
        rate_limit_per_minute: int = 0,
        admit_legacy_surfaces: bool = True,
        trusted_proxies: frozenset[str] | None = None,
    ) -> None:
        self.max_body_bytes = int(max_body_bytes)
        self.rate_limit_per_minute = max(0, int(rate_limit_per_minute))
        self.admit_legacy_surfaces = bool(admit_legacy_surfaces)
        self.trusted_proxies = (
            frozenset(trusted_proxies)
            if trusted_proxies is not None
            else DEFAULT_TRUSTED_PROXIES
        )


class _RateLimiter:
    """Bounded sliding-window counter, one window per client key.

    Concurrency-safe: every ``allow`` call holds the lock, so concurrent
    requests for the same key cannot interleave and over-consume the window.
    State is bounded (``max_keys``) and expires (sliding window).
    """

    def __init__(self, limit: int, window_seconds: int = 60, max_keys: int = 4096) -> None:
        self.limit = limit
        self.window = window_seconds
        self.max_keys = max_keys
        self._hits: dict[str, deque[float]] = {}
        self._last_sweep = 0.0
        self._lock = threading.Lock()

    def allow(
        self, key: str, limit: int | None = None
    ) -> tuple[bool, int]:
        effective_limit = self.limit if limit is None else limit
        if effective_limit <= 0:
            return True, 0
        with self._lock:
            now = time.monotonic()
            if len(self._hits) > self.max_keys:
                self._sweep(now, force=True)
            window = self._hits.setdefault(key, deque())
            cutoff = now - self.window
            while window and window[0] < cutoff:
                window.popleft()
            if len(window) >= effective_limit:
                retry = max(1, int(self.window - (now - window[0])))
                return False, retry
            window.append(now)
            return True, 0

    def _sweep(self, now: float, *, force: bool = False) -> None:
        if not force and now - self._last_sweep < self.window:
            return
        cutoff = now - self.window
        for key in [
            key
            for key, window in self._hits.items()
            if not window or window[-1] < cutoff
        ]:
            self._hits.pop(key, None)
        self._last_sweep = now


def _is_legacy_path(path: str) -> bool:
    """True for a legacy surface, including trailing-slash variants."""
    return path.rstrip("/") in LEGACY_SURFACES


def _client_key(request: Request, settings: SecuritySettings) -> str:
    """Client identity for rate limiting.

    X-Forwarded-For is honored ONLY when the direct client is a trusted
    ingress proxy.  An untrusted client that spoofs a forwarding header is
    rate-limited by its own direct address, so spoofing cannot bypass or
    shift rate limits onto another client.
    """

    direct = request.client.host if request.client else "unknown"
    if settings.trusted_proxies and direct in settings.trusted_proxies:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",", 1)[0].strip() or direct
    return direct


def _security_settings(app: Any) -> SecuritySettings:
    """Resolve the active security settings from the composition, lazily.

    Before startup there is no composition: fail-closed defaults apply.  After
    startup the composition's profile-driven settings are used, so a private
    profile's limits and legacy admission are enforced on every request.
    """

    composition = getattr(app.state, "forge_composition", None)
    if composition is not None and getattr(composition, "security", None) is not None:
        return composition.security
    return _default_security_settings()


def _security_headers(path: str, *, https: bool) -> dict[str, str]:
    headers = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
        "Cross-Origin-Opener-Policy": "same-origin",
    }
    if path.startswith("/forge/") or path.startswith("/api/"):
        headers["Content-Security-Policy"] = _CSP_API
        headers["Cache-Control"] = "no-store"
    elif path.startswith("/cerebus") or path.startswith("/static/"):
        headers["Content-Security-Policy"] = _CSP_FRONTEND
        headers["Cache-Control"] = "no-store"
    if https:
        headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return headers


def install_security(
    app: Any,
    settings: SecuritySettings | None = None,
) -> None:
    """Install admission, size, rate and header controls on the application.

    ``settings`` may be supplied explicitly (tests) or resolved lazily from
    the composition on each request (application startup).

    Registered at import time, before the application starts, because
    Starlette forbids adding middleware once the lifespan has begun.  Body and
    rate settings are resolved lazily from the composition on each request.
    """

    limiter = _RateLimiter(0)  # limit is read lazily from settings per request

    @app.middleware("http")
    async def _security_boundary(request: Request, call_next: Callable[..., Any]):
        path = request.url.path
        effective = settings if settings is not None else _security_settings(
            request.app
        )

        if not effective.admit_legacy_surfaces and _is_legacy_path(path):
            return JSONResponse(
                status_code=404,
                content={"outcome": "NOT_FOUND", "code": "NOT_FOUND"},
            )

        # Enforce the actual received body, not the declared header.  This
        # covers chunked requests and requests without a trustworthy
        # Content-Length.  Reading the body caches it on the request so the
        # route can still read it.
        body = await request.body()
        if len(body) > effective.max_body_bytes:
            return JSONResponse(
                status_code=413,
                content={"outcome": "PAYLOAD_TOO_LARGE", "code": "PAYLOAD_TOO_LARGE"},
            )

        if (
            effective.rate_limit_per_minute > 0
            and path.startswith(("/forge/", "/cerebus"))
        ):
            allowed, retry = limiter.allow(
                _client_key(request, effective),
                limit=effective.rate_limit_per_minute,
            )
            if not allowed:
                response = JSONResponse(
                    status_code=429,
                    content={"outcome": "RATE_LIMITED", "code": "RATE_LIMITED"},
                )
                response.headers["Retry-After"] = str(retry)
                return response

        response = await call_next(request)
        https = request.url.scheme == "https" or request.headers.get(
            "x-forwarded-proto", ""
        ) == "https"
        for name, value in _security_headers(path, https=https).items():
            response.headers.setdefault(name, value)
        return response


def install_error_envelopes(app: Any) -> None:
    """Safe error envelopes: no exception text, no stack, no credential."""

    from app.forge.persistence.port import PersistenceError

    @app.exception_handler(PersistenceError)
    async def _persistence_error(_request: Request, exc: PersistenceError):  # noqa: ANN001
        return JSONResponse(
            status_code=503,
            content={
                "outcome": "DEPENDENCY_UNAVAILABLE",
                "code": "PERSISTENCE_UNAVAILABLE",
                "detail": getattr(exc, "kind", "PERSISTENCE_UNAVAILABLE"),
            },
            headers={"Cache-Control": "no-store"},
        )
