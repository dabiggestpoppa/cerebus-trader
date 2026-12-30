"""Governed Models and Research HTTP surface (BA-54 §11).

Mounted as its own router, like the market surface, so the frozen
``app/forge/service/routes.py`` stays untouched.  Every payload comes from a
governed backend object:

* the frozen III.3 model registry (exact ``model_id`` + ``model_version``),
* the canonical research bundle read from ``corpus/canonical``,
* the statistic registry (source-backed, unratified),
* the shared materialized snapshot store.

Nothing here is a dashboard constant.  A model that is not registered is not
listed as runnable; a card that does not state a field reports it as
unavailable; a statistic is served only with its full identity.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.forge.policy import (
    CAPABILITY_CORPUS_READ_MEMBER,
    CAPABILITY_EVIDENCE_READ_RESEARCH,
    AuthorizationContext,
)
from app.forge.service.app_composition import AppComposition
from app.forge.service.authentication import AuthenticationFailure
from app.forge.service.correlation import generate_request_id, parse_request_id

MODELS_CONTRACT = "FORGE_MODELS_HTTP_V1"


class ModelSummary(BaseModel):
    model_id: str
    model_version: str | None
    title: str | None = None
    layer: str | None = None
    registry_layer: str | None = None
    market_scope: list[str]
    lifecycle: str | None = None
    reported_status: str | None = None
    registry_resolved: bool
    runtime_available: bool
    materializable: bool
    source_path: str | None = None


class ResearchSummary(BaseModel):
    evidence_id: str
    title: str
    instrument: str | None
    reported_status: str | None
    lifecycle: str | None
    sample_size: int | None
    research_generation: str | None
    oos_status: str
    statistic_complete: bool
    unavailable_fields: list[str]


def _envelope(request_id: str, status_code: int, body: dict[str, Any]) -> JSONResponse:
    payload = {"contract": MODELS_CONTRACT, "request_id": request_id, **body}
    response = JSONResponse(status_code=status_code, content=payload)
    response.headers["X-Request-Id"] = request_id
    response.headers["Cache-Control"] = "no-store"
    return response


def _error(
    request_id: str, status_code: int, outcome: str, code: str, detail: str
) -> JSONResponse:
    return _envelope(
        request_id,
        status_code,
        {"outcome": outcome, "code": code, "detail": detail},
    )


def _effective_request_id(inbound: str | None) -> str:
    return parse_request_id(inbound) or generate_request_id()


def _authenticate(authorization: str | None, composition: AppComposition) -> Any:
    try:
        return composition.authentication.authenticate_bearer(
            authorization, allow_anonymous=False
        )
    except AuthenticationFailure:
        return None


def _context_for(principal: Any, composition: AppComposition) -> AuthorizationContext:
    return composition.context_for(principal)


def create_models_router(*, composition: AppComposition) -> APIRouter:
    """Explicit router factory over the one application composition."""

    router = APIRouter(prefix="/forge/v1", tags=["forge-models"])

    # -- inventory ---------------------------------------------------------

    def _model_inventory() -> list[ModelSummary]:
        from app.forge.model_runtime.registry import MODEL_REGISTRY
        from app.forge.service.model_materialization import MATERIALIZABLE_MODELS

        research = composition.research
        cards = {card.model_id: card for card in (research.models if research else ())}
        materializable = set(MATERIALIZABLE_MODELS.values())

        inventory: list[ModelSummary] = []
        for key, entry in sorted(
            MODEL_REGISTRY.items(), key=lambda item: (item[0].model_id, item[0].model_version)
        ):
            card = cards.get(key.model_id)
            inventory.append(
                ModelSummary(
                    model_id=key.model_id,
                    model_version=key.model_version,
                    title=card.title if card else None,
                    layer=card.layer if card else None,
                    registry_layer=entry.layer.value,
                    market_scope=sorted(entry.market_scope or (card.market_scope if card else ())),
                    lifecycle=card.reported_status if card else None,
                    reported_status=card.reported_status if card else None,
                    registry_resolved=True,
                    runtime_available=True,
                    materializable=(key.model_id, key.model_version) in materializable,
                    source_path=card.source_path if card else None,
                )
            )
        # Cards present on disk with no registered runtime are listed as
        # unresolved rather than silently dropped or shown as runnable.
        registered_ids = {key.model_id for key in MODEL_REGISTRY}
        for model_id, card in sorted(cards.items()):
            if model_id in registered_ids:
                continue
            inventory.append(
                ModelSummary(
                    model_id=model_id,
                    model_version=card.model_version,
                    title=card.title,
                    layer=card.layer,
                    registry_layer=None,
                    market_scope=list(card.market_scope),
                    lifecycle=card.reported_status,
                    reported_status=card.reported_status,
                    registry_resolved=False,
                    runtime_available=False,
                    materializable=False,
                    source_path=card.source_path,
                )
            )
        return inventory

    @router.get("/models/readiness", response_model=None)
    def models_readiness(
        x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
    ) -> JSONResponse:
        request_id = _effective_request_id(x_request_id)
        inventory = _model_inventory()
        materialized = {
            instrument_id: snapshot.snapshot_id
            for instrument_id in composition.snapshots.instruments()
            for snapshot in (composition.snapshots.latest(instrument_id),)
            if snapshot is not None
        }
        return _envelope(
            request_id,
            200,
            {
                "outcome": "OK",
                "service": "models",
                "registered": len(inventory),
                "materializable": sum(1 for item in inventory if item.materializable),
                "materialized": materialized,
                "corpus": composition.corpus.status_payload(),
            },
        )

    @router.get("/models", response_model=None)
    def models(
        authorization: str | None = Header(default=None, alias="Authorization"),
        x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
    ) -> JSONResponse:
        request_id = _effective_request_id(x_request_id)
        principal = _authenticate(authorization, composition)
        if principal is None:
            return _error(
                request_id,
                401,
                "AUTHENTICATION_REQUIRED",
                "AUTHENTICATION_REQUIRED",
                "session credential is missing, invalid, expired or revoked",
            )
        if not _context_for(principal, composition).has(CAPABILITY_CORPUS_READ_MEMBER):
            return _error(
                request_id,
                403,
                "CAPABILITY_REQUIRED",
                "CAPABILITY_REQUIRED",
                "authenticated, but this session lacks the corpus.read.member capability",
            )
        inventory = _model_inventory()
        return _envelope(
            request_id,
            200,
            {
                "outcome": "OK",
                "count": len(inventory),
                "models": [item.model_dump() for item in inventory],
            },
        )

    @router.get("/models/{model_id}/snapshot", response_model=None)
    def model_snapshot(
        model_id: str,
        instrument_id: str | None = None,
        as_of: str | None = None,
        snapshot_id: str | None = None,
        model_version: str | None = None,
        provider: str | None = None,
        authorization: str | None = Header(default=None, alias="Authorization"),
        x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
    ) -> JSONResponse:
        request_id = _effective_request_id(x_request_id)
        principal = _authenticate(authorization, composition)
        if principal is None:
            return _error(
                request_id,
                401,
                "AUTHENTICATION_REQUIRED",
                "AUTHENTICATION_REQUIRED",
                "session credential is missing, invalid, expired or revoked",
            )
        if not _context_for(principal, composition).has(CAPABILITY_CORPUS_READ_MEMBER):
            return _error(
                request_id,
                403,
                "CAPABILITY_REQUIRED",
                "CAPABILITY_REQUIRED",
                "authenticated, but this session lacks the corpus.read.member capability",
            )
        # BA-55 §7: an explicit, instrument-bearing lookup.  A historical
        # cutoff resolves the requested checkpoint; it never falls back to the
        # latest snapshot, and it never falls back to another instrument.
        resolution = composition.snapshots.resolve(
            instrument_id=instrument_id,
            model_id=model_id,
            model_version=model_version,
            snapshot_id=snapshot_id,
            as_of=as_of,
            historical=as_of is not None,
        )
        if resolution.snapshot is not None:
            snapshot = resolution.snapshot
            if provider:
                provenance = {
                    part.strip()
                    for part in str(snapshot.source_provenance or "").split(",")
                    if part.strip()
                }
                if provider not in provenance:
                    return _error(
                        request_id,
                        404,
                        "SNAPSHOT_UNAVAILABLE",
                        "PROVIDER_MISMATCH",
                        "the resolved governed snapshot belongs to a different provider",
                    )
            return _envelope(
                request_id,
                200,
                {
                    "outcome": "OK",
                    "resolution": resolution.code,
                    "requested_as_of": as_of,
                    "requested_provider": provider,
                    "snapshot": snapshot.to_dict(),
                },
            )
        return _error(
            request_id,
            404,
            "SNAPSHOT_UNAVAILABLE",
            resolution.code,
            "no governed snapshot matches this instrument, model, version and cutoff",
        )

    @router.get("/models/{model_id}", response_model=None)
    def model_detail(
        model_id: str,
        authorization: str | None = Header(default=None, alias="Authorization"),
        x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
    ) -> JSONResponse:
        request_id = _effective_request_id(x_request_id)
        principal = _authenticate(authorization, composition)
        if principal is None:
            return _error(
                request_id,
                401,
                "AUTHENTICATION_REQUIRED",
                "AUTHENTICATION_REQUIRED",
                "session credential is missing, invalid, expired or revoked",
            )
        if not _context_for(principal, composition).has(CAPABILITY_CORPUS_READ_MEMBER):
            return _error(
                request_id,
                403,
                "CAPABILITY_REQUIRED",
                "CAPABILITY_REQUIRED",
                "authenticated, but this session lacks the corpus.read.member capability",
            )
        for item in _model_inventory():
            if item.model_id == model_id:
                research = composition.research
                claims = (
                    [claim.to_dict() for claim in research.claims_for_model(model_id)]
                    if research
                    else []
                )
                evidence = (
                    [
                        record.to_dict()
                        for record in research.evidence
                        if record.claim_id in {claim["claim_id"] for claim in claims}
                    ]
                    if research
                    else []
                )
                return _envelope(
                    request_id,
                    200,
                    {
                        "outcome": "OK",
                        "model": item.model_dump(),
                        "claims": claims,
                        "evidence": evidence,
                    },
                )
        return _error(
            request_id,
            404,
            "UNKNOWN_MODEL",
            "UNKNOWN_MODEL",
            f"model {model_id!r} is not registered",
        )

    # -- research ----------------------------------------------------------

    @router.get("/research/statistics", response_model=None)
    def research_statistics(
        authorization: str | None = Header(default=None, alias="Authorization"),
        x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
    ) -> JSONResponse:
        request_id = _effective_request_id(x_request_id)
        principal = _authenticate(authorization, composition)
        if principal is None:
            return _error(
                request_id,
                401,
                "AUTHENTICATION_REQUIRED",
                "AUTHENTICATION_REQUIRED",
                "session credential is missing, invalid, expired or revoked",
            )
        if not _context_for(principal, composition).has(
            CAPABILITY_EVIDENCE_READ_RESEARCH
        ):
            return _error(
                request_id,
                403,
                "CAPABILITY_REQUIRED",
                "CAPABILITY_REQUIRED",
                "authenticated, but this session lacks the evidence.read.research capability",
            )
        registry = composition.statistics
        if registry is None:
            return _envelope(
                request_id,
                200,
                {
                    "outcome": "UNAVAILABLE",
                    "gate": "EV-GATE-09",
                    "status": "NO_CANONICAL_CORPUS",
                    "count": 0,
                    "statistics": [],
                },
            )
        return _envelope(
            request_id,
            200,
            {
                "outcome": "OK",
                **registry.status(),
                "count": len(registry.entries()),
                "statistics": [entry.to_dict() for entry in registry.entries()],
            },
        )

    @router.get("/research", response_model=None)
    def research(
        authorization: str | None = Header(default=None, alias="Authorization"),
        x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
    ) -> JSONResponse:
        request_id = _effective_request_id(x_request_id)
        principal = _authenticate(authorization, composition)
        if principal is None:
            return _error(
                request_id,
                401,
                "AUTHENTICATION_REQUIRED",
                "AUTHENTICATION_REQUIRED",
                "session credential is missing, invalid, expired or revoked",
            )
        if not _context_for(principal, composition).has(CAPABILITY_CORPUS_READ_MEMBER):
            return _error(
                request_id,
                403,
                "CAPABILITY_REQUIRED",
                "CAPABILITY_REQUIRED",
                "authenticated, but this session lacks the corpus.read.member capability",
            )
        bundle = composition.research
        if bundle is None:
            return _envelope(
                request_id,
                200,
                {
                    "outcome": "UNAVAILABLE",
                    "status": "NO_CANONICAL_CORPUS",
                    "count": 0,
                    "evidence": [],
                    "note": (
                        "the active corpus mode has no canonical research; "
                        "synthetic statistics are never substituted"
                    ),
                },
            )
        summaries = [
            ResearchSummary(
                evidence_id=record.evidence_id,
                title=record.title,
                instrument=record.instrument,
                reported_status=record.reported_status,
                lifecycle=record.lifecycle.value if record.lifecycle else None,
                sample_size=record.sample_size,
                research_generation=record.research_generation,
                oos_status=record.oos_status,
                statistic_complete=record.is_complete,
                unavailable_fields=list(record.unavailable_fields),
            ).model_dump()
            for record in bundle.evidence
        ]
        return _envelope(
            request_id,
            200,
            {
                "outcome": "OK",
                "count": len(summaries),
                "evidence": summaries,
                "missing_sources": list(bundle.missing_sources),
            },
        )

    @router.get("/research/{evidence_id}", response_model=None)
    def research_detail(
        evidence_id: str,
        authorization: str | None = Header(default=None, alias="Authorization"),
        x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
    ) -> JSONResponse:
        request_id = _effective_request_id(x_request_id)
        principal = _authenticate(authorization, composition)
        if principal is None:
            return _error(
                request_id,
                401,
                "AUTHENTICATION_REQUIRED",
                "AUTHENTICATION_REQUIRED",
                "session credential is missing, invalid, expired or revoked",
            )
        context = _context_for(principal, composition)
        if not context.has(CAPABILITY_CORPUS_READ_MEMBER):
            return _error(
                request_id,
                403,
                "CAPABILITY_REQUIRED",
                "CAPABILITY_REQUIRED",
                "authenticated, but this session lacks the corpus.read.member capability",
            )
        bundle = composition.research
        record = bundle.evidence_by_id(evidence_id) if bundle else None
        if record is None:
            return _error(
                request_id,
                404,
                "UNKNOWN_EVIDENCE",
                "UNKNOWN_EVIDENCE",
                f"evidence {evidence_id!r} is not present in the active corpus",
            )
        payload: dict[str, Any] = {
            "outcome": "OK",
            "evidence_id": record.evidence_id,
            "title": record.title,
            "instrument": record.instrument,
            "claim_id": record.claim_id,
            "reported_status": record.reported_status,
            "lifecycle": record.lifecycle.value if record.lifecycle else None,
            "research_generation": record.research_generation,
            "oos_status": record.oos_status,
            "limitations": list(record.limitations),
            "statistic_complete": record.is_complete,
            "unavailable_fields": list(record.unavailable_fields),
            "source_digest": record.content_digest,
        }
        if context.has(CAPABILITY_EVIDENCE_READ_RESEARCH):
            payload["source_path"] = record.source_path
            payload["provenance"] = record.provenance
            payload["statistic"] = (
                composition.statistics.get(evidence_id).to_dict()
                if composition.statistics is not None
                and composition.statistics.get(evidence_id) is not None
                else None
            )
            payload["reported_rate"] = record.reported_rate
            payload["sample_size"] = record.sample_size
            payload["numerator"] = record.numerator
            payload["denominator"] = record.denominator
        else:
            payload["detail"] = (
                "research-detail payload requires the evidence.read.research "
                "capability"
            )
        return _envelope(request_id, 200, payload)

    return router


__all__ = ["MODELS_CONTRACT", "ModelSummary", "ResearchSummary", "create_models_router"]
