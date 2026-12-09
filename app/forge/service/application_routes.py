"""Application-level operations surface (BA-55 §3/§4/§16).

Three additive endpoints over the one ``AppComposition``:

* readiness — every dependency with its actual state (no secrets);
* profile — the operating profile in force and its declared permissions;
* session revocation — the authenticated caller revokes its own session, which
  is the server side of logout and the proof that revocation is durable.

Nothing here carries a credential in a response, a URL or a frontend asset.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header
from fastapi.responses import JSONResponse

from app.forge.service.app_composition import AppComposition
from app.forge.service.authentication import AuthenticationFailure
from app.forge.service.correlation import generate_request_id, parse_request_id

APPLICATION_CONTRACT = "FORGE_APPLICATION_HTTP_V1"

__all__ = ["APPLICATION_CONTRACT", "create_application_router"]


def _envelope(request_id: str, status_code: int, body: dict[str, Any]) -> JSONResponse:
    payload = {"contract": APPLICATION_CONTRACT, "request_id": request_id, **body}
    response = JSONResponse(status_code=status_code, content=payload)
    response.headers["X-Request-Id"] = request_id
    response.headers["Cache-Control"] = "no-store"
    return response


def create_application_router(*, composition: AppComposition) -> APIRouter:
    router = APIRouter(prefix="/forge/v1", tags=["forge-application"])

    @router.get("/application/readiness", response_model=None)
    def application_readiness(
        x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
    ) -> JSONResponse:
        request_id = parse_request_id(x_request_id) or generate_request_id()
        payload = composition.readiness()
        payload["contract"] = APPLICATION_CONTRACT
        status_code = 200 if payload["status"] == "READY" else 503
        return _envelope(request_id, status_code, payload)

    @router.get("/application/profile", response_model=None)
    def application_profile(
        authorization: str | None = Header(default=None, alias="Authorization"),
        x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
    ) -> JSONResponse:
        request_id = parse_request_id(x_request_id) or generate_request_id()
        try:
            composition.authentication.authenticate_bearer(
                authorization, allow_anonymous=False
            )
        except (AuthenticationFailure, Exception) as exc:  # noqa: BLE001
            if isinstance(exc, AuthenticationFailure):
                return _envelope(
                    request_id,
                    401,
                    {
                        "outcome": "AUTHENTICATION_REQUIRED",
                        "code": "AUTHENTICATION_REQUIRED",
                    },
                )
            raise
        return _envelope(
            request_id,
            200,
            {
                "outcome": "OK",
                "profile": composition.rules.as_dict(),
                "deployment_authorized": composition.rules.deployment_authorized,
                "production_blocked_by": list(composition.rules.blocked_reasons),
            },
        )

    @router.post("/session/revoke", response_model=None)
    def revoke_own_session(
        authorization: str | None = Header(default=None, alias="Authorization"),
        x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
    ) -> JSONResponse:
        request_id = parse_request_id(x_request_id) or generate_request_id()
        try:
            principal = composition.authentication.authenticate_bearer(
                authorization, allow_anonymous=False
            )
        except AuthenticationFailure:
            return _envelope(
                request_id,
                401,
                {"outcome": "SESSION_INVALID", "code": "SESSION_INVALID"},
            )
        session_id = principal.session_id
        if session_id:
            composition.authentication.revoke_session(session_id)
        return _envelope(
            request_id,
            200,
            {"outcome": "SESSION_REVOKED", "session_id": session_id},
        )

    return router
