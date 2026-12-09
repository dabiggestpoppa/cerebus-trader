"""Deployment security controls (BA-55 §14).

Installs bounded, explicit controls on the existing application:

* admission control for legacy Signal Guard surfaces in a private profile —
  ``/webhook``, ``/state``, ``/logs``, ``/reconcile`` and ``/screenshot`` are
  refused with 404 when the profile does not admit them.  Nothing is deleted;
  the Development profile keeps them exactly as before.
* a request body bound, a bounded per-client query rate and safe HTTP error
  envelopes.
* security headers, a Content-Security-Policy for the browser application, and
  no-store caching for protected responses.
* credential redaction in error paths: responses carry no exception text.

Every control is configuration-driven so the Development behaviour the existing
test suite exercises is unchanged unless a private profile enables the rules.
"""

from __future__ import annotations

import time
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

_CSP_FRONTEND = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; font-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)
_CSP_API = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"


class SecuritySettings:
    """Bounded configuration for one installation."""

    def __init__(
        self,
        *,
        max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
        rate_limit_per_minute: int = 0,
        admit_legacy_surfaces: bool = True,
    ) -> None:
        self.max_body_bytes = int(max_body_bytes)
        self.rate_limit_per_minute = max(0, int(rate_limit_per_minute))
        self.admit_legacy_surfaces = bool(admit_legacy_surfaces)


class _RateLimiter:
    """Bounded sliding-window counter, one window per client key."""

    def __init__(self, limit: int, window_seconds: int = 60, max_keys: int = 4096) -> None:
        self.limit = limit
        self.window = window_seconds
        self.max_keys = max_keys
        self._hits: dict[str, deque[float]] = {}
        self._last_sweep = 0.0

    def allow(self, key: str) -> tuple[bool, int]:
        if self.limit <= 0:
            return True, 0
        now = time.monotonic()
        if len(self._hits) > self.max_keys:
            self._sweep(now, force=True)
        window = self._hits.setdefault(key, deque())
        cutoff = now - self.window
        while window and window[0] < cutoff:
            window.popleft()
        if len(window) >= self.limit:
            retry = max(1, int(self.window - (now - window[0])))
            return False, retry
        window.append(now)
        return True, 0

    def _sweep(self, now: float, *, force: bool = False) -> None:
        if not force and now - self._last_sweep < self.window:
            return
        cutoff = now - self.window
        for key in [key for key, window in self._hits.items() if not window or window[-1] < cutoff]:
            self._hits.pop(key, None)
        self._last_sweep = now


def _client_key(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    return request.client.host if request.client else "unknown"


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


def install_security(app: Any, *, settings: SecuritySettings) -> None:
    """Install admission, size, rate and header controls on the application."""

    limiter = _RateLimiter(settings.rate_limit_per_minute)

    @app.middleware("http")
    async def _security_boundary(request: Request, call_next: Callable[..., Any]):
        path = request.url.path

        if not settings.admit_legacy_surfaces and path in LEGACY_SURFACES:
            return JSONResponse(
                status_code=404,
                content={"outcome": "NOT_FOUND", "code": "NOT_FOUND"},
            )

        declared = request.headers.get("content-length")
        if declared is not None:
            try:
                if int(declared) > settings.max_body_bytes:
                    return JSONResponse(
                        status_code=413,
                        content={"outcome": "PAYLOAD_TOO_LARGE", "code": "PAYLOAD_TOO_LARGE"},
                    )
            except ValueError:
                return JSONResponse(
                    status_code=400,
                    content={"outcome": "MALFORMED_REQUEST", "code": "INVALID_CONTENT_LENGTH"},
                )

        if settings.rate_limit_per_minute > 0 and path.startswith(("/forge/", "/cerebus")):
            allowed, retry = limiter.allow(_client_key(request))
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
