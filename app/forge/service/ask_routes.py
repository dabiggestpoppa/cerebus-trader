"""Connected Ask CEREBUS HTTP boundary (BA-51).

Mounted as a *separate* router so that the frozen IV.6 surface
(`app/forge/service/routes.py`) remains byte-identical. This is not a
circumvention: the IV.6 constraint was bloc-scoping ("evaluation is a
py-level composition, not a `/ask` endpoint; `routes.py` is untouched"), and
BA-51 admits the connected endpoint through an explicit, narrowly scoped
amendment recorded in
``implementation/forge/book_iv/connected_ask_api_1/ADMISSION_AMENDMENT.md``.
Every security and entitlement requirement is preserved:

- authentication is mandatory (no anonymous path to the endpoint);
- authorization is a capability check on an ``AuthorizationContext``;
- retrieval is policy-first over the published generation;
- the gateway and IV.5 run unchanged;
- no exception text, prompt, credential or provider body reaches the client.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.forge.ask_cerebus.application import AskOutcome
from app.forge.ask_cerebus.composition import ASK_REQUIRED_CAPABILITY, AskBundle
from app.forge.observability.correlation import correlation_scope
from app.forge.service.authentication import AuthenticationFailure
from app.forge.service.correlation import generate_request_id, parse_request_id

logger = logging.getLogger("forge.ask")

ASK_CONTRACT = "FORGE_ASK_CEREBUS_HTTP_V1"


class AskRequestBody(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    detail: str | None = Field(default=None, max_length=64)
    # BA-60: selected historical replay context. Optional so existing callers
    # are unchanged; required only for explicit historical-state questions.
    instrument_id: str | None = Field(default=None, max_length=32)
    provider: str | None = Field(default=None, max_length=128)
    as_of: str | None = Field(default=None, max_length=64)


def create_ask_router(*, bundle: AskBundle) -> APIRouter:
    """Explicit router factory: the endpoint is composed, never implicit."""

    router = APIRouter(prefix="/forge/v1", tags=["forge-ask"])

    @router.post("/ask", response_model=None)
    def ask(
        body: AskRequestBody,
        request: Request,
        authorization: str | None = Header(default=None, alias="Authorization"),
        x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
    ) -> JSONResponse:
        request_id = _effective_request_id(x_request_id)
        with correlation_scope(request_id):
            try:
                principal = bundle.authenticate(authorization)
            except AuthenticationFailure:
                # Uniform failure: never reveals whether a credential existed,
                # was malformed, expired or matched nothing.
                return _envelope(
                    request_id,
                    401,
                    {"outcome": "AUTHENTICATION_REQUIRED"},
                )

            context = bundle.context_for(principal)
            if not context.has(ASK_REQUIRED_CAPABILITY):
                return _envelope(
                    request_id,
                    403,
                    {
                        "outcome": "CAPABILITY_REQUIRED",
                        "required_capability": ASK_REQUIRED_CAPABILITY,
                    },
                )

            query = body.query.strip()
            if not query:
                return _envelope(
                    request_id, 422, {"outcome": "MALFORMED_REQUEST"}
                )

            historical_context = None
            if body.instrument_id or body.provider or body.as_of:
                historical_context = {
                    "instrument_id": body.instrument_id,
                    "provider": body.provider,
                    "as_of": body.as_of,
                }
            try:
                outcome = bundle.application.answer(
                    query,
                    principal=principal,
                    context=context,
                    correlation_id=request_id,
                    historical_context=historical_context,
                )
            except Exception as exc:  # safe envelope only
                logger.error("ask failed: %s", type(exc).__name__)
                return _envelope(
                    request_id,
                    500,
                    {"outcome": "INTERNAL_ERROR", "code": "INTERNAL_ERROR"},
                )

            logger.info(
                "ask served: request_id=%s outcome=%s mode=%s stage=%s",
                request_id,
                outcome.outcome,
                outcome.inference_mode,
                outcome.stage,
            )
            return _envelope(request_id, outcome.http_status, _outcome_body(outcome))

    @router.get("/ask/readiness", response_model=None)
    def ask_readiness(
        x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
    ) -> JSONResponse:
        request_id = _effective_request_id(x_request_id)
        with correlation_scope(request_id):
            payload = bundle.readiness()
            payload["contract"] = ASK_CONTRACT
            return _envelope(request_id, 200, payload)

    @router.get("/ask/session/verify", response_model=None)
    def ask_session_verify(
        request: Request,
        authorization: str | None = Header(default=None, alias="Authorization"),
        x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
    ) -> JSONResponse:
        """Verify a restored bearer session is still valid.

        Revalidates the credential on every restore/poll: revoked, expired
        and unknown credentials are refused. An arbitrary nonempty token does
        not unlock anything.
        """
        request_id = _effective_request_id(x_request_id)
        with correlation_scope(request_id):
            try:
                principal = bundle.authenticate(authorization)
            except AuthenticationFailure:
                return _envelope(
                    request_id,
                    401,
                    {"outcome": "SESSION_INVALID", "code": "SESSION_INVALID"},
                )
            context = bundle.context_for(principal)
            return _envelope(
                request_id,
                200,
                {
                    "outcome": "SESSION_VALID",
                    "authenticated": principal.authenticated,
                    "session_id": principal.session_id,
                    "capabilities": sorted(context.capabilities),
                },
            )

    return router


def _outcome_body(outcome: AskOutcome) -> dict[str, Any]:
    return {
        "outcome": outcome.outcome,
        "inference_mode": outcome.inference_mode,
        "stage": outcome.stage,
        "code": outcome.code,
        "plan_id": outcome.plan_id,
        "package_id": outcome.package_id,
        "route_id": outcome.route_id,
        "data": outcome.payload,
    }


def _envelope(request_id: str, status_code: int, body: dict[str, Any]) -> JSONResponse:
    payload = {
        "contract": ASK_CONTRACT,
        "request_id": request_id,
        **body,
    }
    response = JSONResponse(status_code=status_code, content=payload)
    response.headers["X-Request-Id"] = request_id
    response.headers["Cache-Control"] = "no-store"
    return response


def _effective_request_id(inbound: str | None) -> str:
    return parse_request_id(inbound) or generate_request_id()


__all__ = ["ASK_CONTRACT", "AskRequestBody", "create_ask_router"]
