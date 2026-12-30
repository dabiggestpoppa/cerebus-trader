"""Governed market HTTP boundary (BA-53).

Mounted as a separate router so frozen `app/forge/service/routes.py` stays
byte-identical. Every protected surface is authenticated and capability-gated:

    GET /forge/v1/markets          -> every configured instrument state
    GET /forge/v1/markets/{instrument} -> governed market view
    GET /forge/v1/markets/{instrument}/bars -> bounded canonical bars
    GET /forge/v1/markets/readiness  -> observed feed readiness (anonymous)

Only authorized consumer data is returned. No raw provider payloads,
credentials, internal storage paths or secrets ever leave this boundary.
Historical extraction is bounded by admitted resolutions (M5/H1) and a
maximum window; a forming bar is never reported as final.

This module lives in the service layer (alongside `ask_routes.py`), not in
the deterministic `app.forge.market_data` kernel, which must remain free of
any serving surface.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.forge.market_data.errors import UnknownAliasError
from app.forge.service.gold_structure import GOLD_STRUCTURE_CONTRACT
from app.forge.service.market_feed import BarSummary, MarketDataFeed, MarketView
from app.forge.service.observation_store import ProviderSelectionRequired
from app.forge.policy import (
    CAPABILITY_CORPUS_READ_MEMBER,
    AuthorizationContext,
)
from app.forge.service.authentication import AuthenticationFailure
from app.forge.service.correlation import generate_request_id, parse_request_id

MARKET_CONTRACT = "FORGE_MARKETS_HTTP_V1"

#: Admitted resolutions for the governed market surface (M5 and H1 per BA-53).
ADMITTED_TIMEFRAMES = frozenset({"M5", "H1"})

#: Maximum historical lookback window for a bounded bars request.
MAX_HISTORICAL_WINDOW = timedelta(days=365 * 5)


class MarketInstrumentSummary(BaseModel):
    instrument_id: str
    symbol: str
    asset_class: str
    state: str
    reason: str | None = None
    provider: str | None = None
    last_observation: str | None = None


class MarketViewResponse(BaseModel):
    instrument_id: str
    symbol: str
    asset_class: str
    state: str
    feed_type: str | None
    provider: str | None
    last_price: str | None
    last_observation: str | None
    freshness: str
    session_state: str | None
    daily_structure: dict[str, Any] | None
    weekly_structure: dict[str, Any] | None
    monthly_structure: dict[str, Any] | None
    active_model: str | None
    directional_bias: dict[str, Any] | None
    structural_levels: list[dict[str, Any]]
    setup_eligibility: str | None
    evidence_available: bool
    data_is_recorded_fixture: bool
    data_is_synthetic: bool
    as_of: str
    # BA-54: qualification axes are separate from data availability.
    data_source: str | None = None
    session_basis: str = "NO_CANONICAL_SESSION_DEFINITION"
    qualification: dict[str, Any] | None = None
    model_snapshot: dict[str, Any] | None = None
    materialization: dict[str, Any] | None = None


class BarSummaryResponse(BaseModel):
    instrument_id: str
    timeframe: str
    open_time: str
    close_time: str
    open: str
    high: str
    low: str
    close: str
    volume: str | None
    provider: str
    finality: str
    source_timestamp: str
    provenance: str


class ReadinessResponse(BaseModel):
    service: str
    status: str
    configured_at: str | None
    summary: dict[str, Any]
    instruments: list[dict[str, Any]]
    note: str


def _envelope(request_id: str, status_code: int, body: dict[str, Any]) -> JSONResponse:
    payload = {"contract": MARKET_CONTRACT, "request_id": request_id, **body}
    response = JSONResponse(status_code=status_code, content=payload)
    response.headers["X-Request-Id"] = request_id
    response.headers["Cache-Control"] = "no-store"
    return response


def _error(
    request_id: str,
    status_code: int,
    outcome: str,
    code: str,
    detail: str,
    extra: dict[str, Any] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {"outcome": outcome, "code": code, "detail": detail}
    if extra:
        body.update(extra)
    return _envelope(request_id, status_code, body)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _effective_request_id(inbound: str | None) -> str:
    return parse_request_id(inbound) or generate_request_id()


def _authenticate(authorization: str | None, authentication: Any) -> Any:
    try:
        return authentication.authenticate_bearer(authorization, allow_anonymous=False)
    except AuthenticationFailure:
        return None


def _context_for(principal: Any) -> AuthorizationContext:
    capabilities: set[str] = set()
    for role in getattr(principal, "roles", frozenset()):
        capabilities.update(_role_capabilities(role))
    return AuthorizationContext(capabilities=frozenset(capabilities))


def _role_capabilities(role: Any) -> frozenset[str]:
    from app.forge.identity import IdentityRole

    mapping = {
        IdentityRole.USER: frozenset(),
        IdentityRole.SERVICE: frozenset({CAPABILITY_CORPUS_READ_MEMBER}),
        IdentityRole.SUPPORT_ADMIN: frozenset({CAPABILITY_CORPUS_READ_MEMBER}),
        IdentityRole.RESEARCH_ADMIN: frozenset({CAPABILITY_CORPUS_READ_MEMBER}),
        IdentityRole.SYSTEM_ADMIN: frozenset({CAPABILITY_CORPUS_READ_MEMBER}),
    }
    return mapping.get(role, frozenset())


def create_market_router(
    *,
    feed: MarketDataFeed,
    authentication: Any,
    structure: Any = None,
) -> APIRouter:
    """Explicit router factory: composition is intentional, not implicit."""
    router = APIRouter(prefix="/forge/v1", tags=["forge-markets"])

    @router.get("/markets/readiness", response_model=None)
    def markets_readiness(
        x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
    ) -> JSONResponse:
        """Readiness is anonymous: it discloses observed dependency state only.

        No credential is required to learn whether the feed is configured;
        protected market data remains behind the authenticated surfaces above.
        """
        request_id = _effective_request_id(x_request_id)
        readiness = feed.readiness()
        return _envelope(
            request_id,
            200,
            {
                "outcome": "OK",
                "service": readiness["service"],
                "status": readiness["status"],
                "configured_at": readiness["configured_at"],
                "summary": readiness["summary"],
                "instruments": readiness["instruments"],
                "note": readiness["note"],
            },
        )

    @router.get("/markets", response_model=None)
    def markets(
        request: Request,
        authorization: str | None = Header(default=None, alias="Authorization"),
        x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
    ) -> JSONResponse:
        request_id = _effective_request_id(x_request_id)
        principal = _authenticate(authorization, authentication)
        if principal is None:
            return _error(
                request_id,
                401,
                "AUTHENTICATION_REQUIRED",
                "AUTHENTICATION_REQUIRED",
                "session credential is missing, invalid, expired or revoked",
            )
        context = _context_for(principal)
        if not context.has(CAPABILITY_CORPUS_READ_MEMBER):
            return _error(
                request_id,
                403,
                "CAPABILITY_REQUIRED",
                "CAPABILITY_REQUIRED",
                "authenticated, but this session lacks the corpus.read.member capability",
            )
        summaries = [
            MarketInstrumentSummary(
                instrument_id=item["instrument_id"],
                symbol=item["symbol"],
                asset_class=item["asset_class"],
                state=item["state"],
                reason=item.get("reason"),
                provider=item.get("provider"),
                last_observation=item.get("last_observation"),
            )
            for item in feed.instruments()
        ]
        return _envelope(
            request_id,
            200,
            {
                "outcome": "OK",
                "instrument_count": len(summaries),
                "instruments": [s.model_dump() for s in summaries],
            },
        )

    @router.get("/markets/{instrument_id}", response_model=None)
    def market_instrument(
        instrument_id: str,
        request: Request,
        authorization: str | None = Header(default=None, alias="Authorization"),
        x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
    ) -> JSONResponse:
        request_id = _effective_request_id(x_request_id)
        principal = _authenticate(authorization, authentication)
        if principal is None:
            return _error(
                request_id,
                401,
                "AUTHENTICATION_REQUIRED",
                "AUTHENTICATION_REQUIRED",
                "session credential is missing, invalid, expired or revoked",
            )
        context = _context_for(principal)
        if not context.has(CAPABILITY_CORPUS_READ_MEMBER):
            return _error(
                request_id,
                403,
                "CAPABILITY_REQUIRED",
                "CAPABILITY_REQUIRED",
                "authenticated, but this session lacks the corpus.read.member capability",
            )
        try:
            view: MarketView = feed.market_view(instrument_id)
        except UnknownAliasError:
            return _error(
                request_id,
                404,
                "UNKNOWN_INSTRUMENT",
                "UNKNOWN_INSTRUMENT",
                f"instrument {instrument_id!r} is not authorized",
            )
        return _envelope(
            request_id,
            200,
            {
                "outcome": "OK",
                "market": MarketViewResponse(
                    instrument_id=view.instrument_id,
                    symbol=view.symbol,
                    asset_class=view.asset_class,
                    state=view.state.value,
                    feed_type=view.feed_type,
                    provider=view.provider,
                    last_price=view.last_price,
                    last_observation=view.last_observation,
                    freshness=view.freshness,
                    session_state=view.session_state,
                    daily_structure=view.daily_structure,
                    weekly_structure=view.weekly_structure,
                    monthly_structure=view.monthly_structure,
                    active_model=view.active_model,
                    directional_bias=view.directional_bias,
                    structural_levels=[dict(level) for level in view.structural_levels],
                    setup_eligibility=view.setup_eligibility,
                    evidence_available=view.evidence_available,
                    data_is_recorded_fixture=view.data_is_recorded_fixture,
                    data_is_synthetic=view.data_is_synthetic,
                    as_of=view.as_of,
                    data_source=view.data_source,
                    session_basis=view.session_basis,
                    qualification=view.qualification,
                    model_snapshot=view.model_snapshot,
                    materialization=view.materialization,
                ).model_dump(),
            },
        )

    @router.get("/markets/{instrument_id}/bars", response_model=None)
    def market_bars(
        instrument_id: str,
        timeframe: str | None = Query(default=None),
        start: str | None = Query(default=None),
        end: str | None = Query(default=None),
        as_of: str | None = Query(default=None),
        provider: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        authorization: str | None = Header(default=None, alias="Authorization"),
        x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
    ) -> JSONResponse:
        request_id = _effective_request_id(x_request_id)
        principal = _authenticate(authorization, authentication)
        if principal is None:
            return _error(
                request_id,
                401,
                "AUTHENTICATION_REQUIRED",
                "AUTHENTICATION_REQUIRED",
                "session credential is missing, invalid, expired or revoked",
            )
        context = _context_for(principal)
        if not context.has(CAPABILITY_CORPUS_READ_MEMBER):
            return _error(
                request_id,
                403,
                "CAPABILITY_REQUIRED",
                "CAPABILITY_REQUIRED",
                "authenticated, but this session lacks the corpus.read.member capability",
            )
        history_timeframes = set(feed.history_timeframes(instrument_id))
        if timeframe is None:
            # BA-59: a bare bars request resolves to recorded M1 history when
            # present, so the default surface is nonzero for imported Gold.
            if "M1" in history_timeframes:
                timeframe = "M1"
            elif history_timeframes:
                timeframe = sorted(history_timeframes)[0]
            else:
                timeframe = "M5"
        admitted = set(ADMITTED_TIMEFRAMES) | history_timeframes
        if timeframe not in admitted:
            return _error(
                request_id,
                422,
                "UNADMITTED_RESOLUTION",
                "UNADMITTED_RESOLUTION",
                f"timeframe {timeframe!r} is not admitted; admitted: {sorted(admitted)}",
            )
        if not feed.instrument_serves_timeframe(instrument_id, timeframe):
            return _error(
                request_id,
                404,
                "INSTRUMENT_NOT_SERVED",
                "INSTRUMENT_NOT_SERVED",
                f"instrument {instrument_id!r} does not serve timeframe {timeframe}",
            )

        start_dt: datetime | None = None
        end_dt: datetime | None = None
        as_of_dt: datetime | None = None
        now = feed.clock() or datetime(1970, 1, 1, tzinfo=timezone.utc)
        if as_of is not None:
            try:
                as_of_dt = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
                if as_of_dt.tzinfo is None:
                    return _error(
                        request_id, 422, "MALFORMED_REQUEST", "MALFORMED_REQUEST", "as_of must be timezone-aware"
                    )
            except ValueError:
                return _error(
                    request_id, 422, "MALFORMED_REQUEST", "MALFORMED_REQUEST", "as_of is not an ISO-8601 timestamp"
                )
        history_tfs = set(feed.history_timeframes(instrument_id))
        available_providers: list[str] = []
        selected_provider: str | None = None
        if timeframe in history_tfs:
            coverage_rows = feed.history_providers(instrument_id, timeframe)
            available_providers = sorted(
                {str(row.get("provider_id")) for row in coverage_rows if row.get("provider_id")}
            )
            if provider is not None:
                if provider not in available_providers:
                    return _error(
                        request_id,
                        422,
                        "PROVIDER_NOT_AVAILABLE",
                        "PROVIDER_NOT_AVAILABLE",
                        f"provider {provider!r} has no recorded {timeframe} observations",
                        {"available_providers": available_providers},
                    )
                selected_provider = provider
            elif len(available_providers) > 1:
                return _error(
                    request_id,
                    409,
                    "PROVIDER_SELECTION_REQUIRED",
                    "PROVIDER_SELECTION_REQUIRED",
                    "multiple historical providers exist for this series; select one explicitly",
                    {"available_providers": available_providers, "timeframe": timeframe},
                )
            elif available_providers:
                selected_provider = available_providers[0]
        if start is not None:
            try:
                start_dt = datetime.fromisoformat(start.replace("Z", "+00:00"))
                if start_dt.tzinfo is None:
                    return _error(
                        request_id, 422, "MALFORMED_REQUEST", "MALFORMED_REQUEST", "start must be timezone-aware"
                    )
            except ValueError:
                return _error(
                    request_id, 422, "MALFORMED_REQUEST", "MALFORMED_REQUEST", "start is not an ISO-8601 timestamp"
                )
        if end is not None:
            try:
                end_dt = datetime.fromisoformat(end.replace("Z", "+00:00"))
                if end_dt.tzinfo is None:
                    return _error(
                        request_id, 422, "MALFORMED_REQUEST", "MALFORMED_REQUEST", "end must be timezone-aware"
                    )
            except ValueError:
                return _error(
                    request_id, 422, "MALFORMED_REQUEST", "MALFORMED_REQUEST", "end is not an ISO-8601 timestamp"
                )
        if end_dt is not None and start_dt is not None and end_dt <= start_dt:
            return _error(
                request_id, 422, "MALFORMED_REQUEST", "MALFORMED_REQUEST", "end must be after start"
            )
        if (
            start_dt is not None
            and end_dt is not None
            and (end_dt - start_dt) > MAX_HISTORICAL_WINDOW
        ):
            return _error(
                request_id,
                422,
                "WINDOW_TOO_LARGE",
                "WINDOW_TOO_LARGE",
                f"historical window exceeds {MAX_HISTORICAL_WINDOW.days} days",
            )
        if as_of_dt is not None:
            if end_dt is not None and end_dt > as_of_dt:
                end_dt = as_of_dt
            elif end_dt is None:
                end_dt = as_of_dt
        if end_dt is None and start is None:
            # BA-59/BA-60: anchor the default window to the newest recorded
            # bar of the selected provider so recorded history remains visible
            # when the latest bar is older than the wall-clock window.
            try:
                recorded_end = feed.latest_recorded_close(
                    instrument_id, timeframe, provider=selected_provider
                )
            except ProviderSelectionRequired as exc:
                return _error(
                    request_id,
                    409,
                    "PROVIDER_SELECTION_REQUIRED",
                    "PROVIDER_SELECTION_REQUIRED",
                    str(exc),
                    {"available_providers": list(exc.providers), "timeframe": timeframe},
                )
            if recorded_end is not None:
                end_dt = recorded_end
        if end_dt is None:
            end_dt = now
        if start_dt is None:
            default_days = {
                "M1": 3,
                "M5": 7,
                "M15": 14,
                "M30": 21,
                "H1": 90,
                "H4": 365,
                "D1": 365 * 4,
            }.get(timeframe, 30)
            start_dt = end_dt - timedelta(days=default_days)

        try:
            bars = feed.bars_for(
                instrument_id,
                timeframe,
                start=start_dt,
                end=end_dt,
                limit=limit,
                provider=selected_provider,
                as_of=as_of_dt,
            )
        except ProviderSelectionRequired as exc:
            return _error(
                request_id,
                409,
                "PROVIDER_SELECTION_REQUIRED",
                "PROVIDER_SELECTION_REQUIRED",
                str(exc),
                {"available_providers": list(exc.providers), "timeframe": timeframe},
            )
        except Exception as exc:  # feed not configured for instrument
            return _error(request_id, 422, "FEED_UNAVAILABLE", "FEED_UNAVAILABLE", str(exc))

        return _envelope(
            request_id,
            200,
            {
                "outcome": "OK",
                "instrument_id": instrument_id,
                "timeframe": timeframe,
                "provider": selected_provider,
                "available_providers": available_providers,
                "cutoff": _iso(as_of_dt or end_dt),
                "count": len(bars),
                "bars": [
                    BarSummaryResponse(
                        instrument_id=b.instrument_id,
                        timeframe=b.timeframe,
                        open_time=b.open_time,
                        close_time=b.close_time,
                        open=b.open,
                        high=b.high,
                        low=b.low,
                        close=b.close,
                        volume=b.volume,
                        provider=b.provider,
                        finality=b.finality,
                        source_timestamp=b.source_timestamp,
                        provenance=b.provenance,
                    ).model_dump()
                    for b in bars
                ],
                "as_of": now.isoformat().replace("+00:00", "Z"),
            },
        )

    @router.get("/markets/{instrument_id}/structure", response_model=None)
    def market_structure(
        instrument_id: str,
        as_of: str | None = Query(default=None),
        provider: str | None = Query(default=None),
        authorization: str | None = Header(default=None, alias="Authorization"),
        x_request_id: str | None = Header(default=None, alias="X-Request-Id"),
    ) -> JSONResponse:
        """Gold L1/L2/L3 structural calculations over recorded bars.

        Every value is calculated chronologically from recorded H1 bars and
        carries its source citation.  Unsupported or unavailable calculations
        stay explicitly unavailable.  No entry signal or advice is emitted.
        """
        request_id = _effective_request_id(x_request_id)
        principal = _authenticate(authorization, authentication)
        if principal is None:
            return _error(
                request_id,
                401,
                "AUTHENTICATION_REQUIRED",
                "AUTHENTICATION_REQUIRED",
                "session credential is missing, invalid, expired or revoked",
            )
        context = _context_for(principal)
        if not context.has(CAPABILITY_CORPUS_READ_MEMBER):
            return _error(
                request_id,
                403,
                "CAPABILITY_REQUIRED",
                "CAPABILITY_REQUIRED",
                "authenticated, but this session lacks the corpus.read.member capability",
            )
        try:
            feed._registry.get(instrument_id)
        except UnknownAliasError:
            return _error(
                request_id,
                404,
                "UNKNOWN_INSTRUMENT",
                "UNKNOWN_INSTRUMENT",
                f"instrument {instrument_id!r} is not authorized",
            )
        as_of_dt: datetime | None = None
        if as_of is not None:
            try:
                as_of_dt = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
                if as_of_dt.tzinfo is None:
                    return _error(
                        request_id, 422, "MALFORMED_REQUEST", "MALFORMED_REQUEST", "as_of must be timezone-aware"
                    )
            except ValueError:
                return _error(
                    request_id, 422, "MALFORMED_REQUEST", "MALFORMED_REQUEST", "as_of is not an ISO-8601 timestamp"
                )
        if instrument_id != "XAUUSD":
            return _envelope(
                request_id,
                200,
                {
                    "outcome": "OK",
                    "instrument_id": instrument_id,
                    "structure": {
                        "contract": GOLD_STRUCTURE_CONTRACT,
                        "status": "UNAVAILABLE",
                        "state": "UNAVAILABLE",
                        "reason": "NO_CANONICAL_GOLD_MODEL_FOR_INSTRUMENT",
                    },
                },
            )
        if structure is None:
            return _envelope(
                request_id,
                200,
                {
                    "outcome": "OK",
                    "instrument_id": instrument_id,
                    "structure": {
                        "contract": GOLD_STRUCTURE_CONTRACT,
                        "status": "UNAVAILABLE",
                        "state": "UNAVAILABLE",
                        "reason": "STRUCTURE_SERVICE_NOT_ATTACHED",
                    },
                },
            )
        payload = structure.compute(as_of=as_of_dt, provider=provider)
        return _envelope(
            request_id,
            200,
            {
                "outcome": "OK",
                "instrument_id": instrument_id,
                "structure": payload,
            },
        )

    return router


__all__ = [
    "MARKET_CONTRACT",
    "ADMITTED_TIMEFRAMES",
    "MAX_HISTORICAL_WINDOW",
    "create_market_router",
]
