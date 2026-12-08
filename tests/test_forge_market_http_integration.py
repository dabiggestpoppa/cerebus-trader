"""BA-53 governed market HTTP integration tests.

Every test drives ``create_market_router()`` through FastAPI's TestClient,
so the asserted behavior is the application's, not a component's:

    bearer auth -> capability gate -> instrument resolution -> bounded bars
    -> canonical normalization -> governed HTTP envelope

Deterministic, offline, no network, no credentials, no wall clock. A stub
provider modeled on ``_StubProvider`` in
``tests/test_forge_market_data_provider_integration.py`` serves scripted
``RawCandle``/``CandlePage`` fixtures; normalization is the frozen III.1
kernel. XAUUSD (twelvedata: XAU/USD) is the instrument under test.

Nothing here fabricates prices, fills gaps, or promotes a forming bar to
final.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.forge.identity import IdentityRole
from app.forge.market_data.bars import ProvenanceKind
from app.forge.market_data_ingest.contract import CandlePage, RawCandle
from app.forge.market_data_ingest.registry import build_ingest_registry
from app.forge.persistence.memory import InMemoryPersistenceGateway
from app.forge.providers.doctrine import ProviderHealth
from app.forge.service.ask_routes import create_ask_router
from app.forge.service.authentication import ForgeAuthenticationService
from app.forge.service.market_feed import MarketDataFeed, MarketState
from app.forge.service.market_routes import (
    ADMITTED_TIMEFRAMES,
    MARKET_CONTRACT,
    create_market_router,
)

from app.forge.ask_cerebus.composition import build_offline_bundle

UTC = timezone.utc
NOW = datetime(2026, 3, 3, 8, 3, tzinfo=UTC)
START = datetime(2026, 3, 3, 0, 0, tzinfo=UTC)
FIVE_YEARS_PLUS = timedelta(days=365 * 5 + 1)


class _StubProvider:
    """Minimal MarketDataProvider for market HTTP tests.

    Declares XAUUSD on M5/H1 for twelvedata and returns scripted pages.
    Provider identity travels as provenance on every bar; the adapter never
    computes sessions, research days, or finality.
    """

    def __init__(
        self,
        provider_id: str,
        *,
        error: Exception | None = None,
        candles=(),
    ) -> None:
        self.provider_id = provider_id
        self._error = error
        self._candles = tuple(candles)
        self.calls = 0

    def capabilities(self):
        from app.forge.market_data_ingest.contract import ProviderCapabilities

        return ProviderCapabilities(
            provider_id=self.provider_id,
            instruments=frozenset({"XAUUSD"}),
            timeframes=frozenset({"M5", "H1"}),
            historical=True,
            streaming=False,
            revision_support=False,
            finality_signal=False,
            max_page_size=100,
        )

    def fetch(self, request):  # noqa: ANN001
        self.calls += 1
        if self._error is not None:
            raise self._error
        return CandlePage(candles=self._candles)

    def stream(self, request):  # pragma: no cover - not used
        return iter(())

    def health(self):  # noqa: ANN001
        return ProviderHealth(
            provider_type="market_data",
            provider_name=self.provider_id,
            status="healthy",
        )

    def close(self) -> None:
        return None


def _candle(
    index: int = 0,
    *,
    instrument: str = "XAUUSD",
    provider: str = "twelvedata",
    start: datetime = START,
    timeframe: str = "M5",
    close_price: Decimal | None = None,
    source_offset: int = 3,
    finality_hint: str | None = None,
) -> RawCandle:
    step = timedelta(minutes=5 if timeframe == "M5" else 60)
    opened = start + step * index
    base = Decimal("2385.00") + Decimal(index) * Decimal("0.35")
    close = close_price if close_price is not None else base + Decimal("0.50")
    return RawCandle(
        provider_id=provider,
        source_symbol="XAU/USD",
        instrument_id=instrument,
        timeframe=timeframe,
        open_time=opened,
        close_time=opened + step,
        open=base,
        high=max(base, close) + Decimal("0.35"),
        low=min(base, close) - Decimal("0.35"),
        close=close,
        volume=Decimal("1"),
        source_timestamp=opened + timedelta(seconds=source_offset),
        finality_hint=finality_hint,
    )


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def registry():
    return build_ingest_registry()


@pytest.fixture
def feed(registry):
    return MarketDataFeed(registry, clock=lambda: NOW)


@pytest.fixture
def gateway():
    return InMemoryPersistenceGateway()


@pytest.fixture
def auth(gateway):
    return ForgeAuthenticationService(gateway)


def _issue(auth, gateway, *, role: IdentityRole, ttl_minutes: int = 30):
    from app.forge.identity import ForgeUser

    user = ForgeUser.create(
        roles=frozenset({role}), display_label=f"test {role.value}"
    )
    gateway.create_user(user)
    issued = auth.open_session(user, ttl=timedelta(minutes=ttl_minutes))
    return issued.bearer_token, issued.session.session_id


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _market_client(feed, auth):
    app = FastAPI()
    app.include_router(create_market_router(feed=feed, authentication=auth))
    return TestClient(app)


def _ask_client(bundle):
    app = FastAPI()
    app.include_router(create_ask_router(bundle=bundle))
    return TestClient(app)


# ---------------------------------------------------------------------------
# Configure the feed with a live provider for XAUUSD
# ---------------------------------------------------------------------------


@pytest.fixture
def configured_feed(feed):
    provider = _StubProvider("twelvedata", candles=[_candle(i) for i in range(6)])
    feed.configure_feed("twelvedata", provider, ["XAUUSD"])
    feed.ingest_window(
        "XAUUSD",
        "M5",
        START,
        START + timedelta(hours=1),
        provenance=ProvenanceKind.SOURCE_SLICE,
        source_ref="twelvedata:XAU/USD:M5:fixture",
    )
    return feed


# ---------------------------------------------------------------------------
# A — Market request authentication (401 without valid bearer)
# ---------------------------------------------------------------------------


def test_markets_list_requires_authentication(configured_feed, auth):
    client = _market_client(configured_feed, auth)
    response = client.get("/forge/v1/markets")
    assert response.status_code == 401
    body = response.json()
    assert body["outcome"] == "AUTHENTICATION_REQUIRED"
    assert "token" not in json.dumps(body).lower()


def test_markets_instrument_requires_authentication(configured_feed, auth):
    client = _market_client(configured_feed, auth)
    response = client.get("/forge/v1/markets/XAUUSD")
    assert response.status_code == 401
    assert response.json()["outcome"] == "AUTHENTICATION_REQUIRED"


def test_markets_bars_requires_authentication(configured_feed, auth):
    client = _market_client(configured_feed, auth)
    response = client.get("/forge/v1/markets/XAUUSD/bars")
    assert response.status_code == 401
    assert response.json()["outcome"] == "AUTHENTICATION_REQUIRED"


def test_invalid_bearer_is_refused(configured_feed, auth):
    client = _market_client(configured_feed, auth)
    response = client.get(
        "/forge/v1/markets", headers=_bearer("not-a-real-session")
    )
    assert response.status_code == 401
    assert response.json()["outcome"] == "AUTHENTICATION_REQUIRED"


def test_malformed_scheme_is_refused(configured_feed, auth):
    client = _market_client(configured_feed, auth)
    response = client.get("/forge/v1/markets", headers={"Authorization": "Basic abc"})
    assert response.status_code == 401


def test_valid_dev_token_unlocks_markets_list(configured_feed, auth, gateway):
    token, _ = _issue(auth, gateway, role=IdentityRole.RESEARCH_ADMIN)
    client = _market_client(configured_feed, auth)
    response = client.get("/forge/v1/markets", headers=_bearer(token))
    assert response.status_code == 200
    body = response.json()
    assert body["contract"] == MARKET_CONTRACT
    assert body["outcome"] == "OK"
    assert body["instrument_count"] >= 1
    ids = {item["instrument_id"] for item in body["instruments"]}
    assert "XAUUSD" in ids


# ---------------------------------------------------------------------------
# B — Capability enforcement (403 when principal lacks corpus.read.member)
# ---------------------------------------------------------------------------


def test_user_role_without_capability_is_forbidden(configured_feed, auth, gateway):
    token, _ = _issue(auth, gateway, role=IdentityRole.USER)
    client = _market_client(configured_feed, auth)
    response = client.get("/forge/v1/markets/XAUUSD", headers=_bearer(token))
    assert response.status_code == 403
    body = response.json()
    assert body["outcome"] == "CAPABILITY_REQUIRED"


def test_research_admin_has_capability(configured_feed, auth, gateway):
    token, _ = _issue(auth, gateway, role=IdentityRole.RESEARCH_ADMIN)
    client = _market_client(configured_feed, auth)
    response = client.get("/forge/v1/markets/XAUUSD", headers=_bearer(token))
    assert response.status_code == 200


# ---------------------------------------------------------------------------
# C — Correct instrument identity
# ---------------------------------------------------------------------------


def test_unknown_instrument_returns_404(configured_feed, auth, gateway):
    token, _ = _issue(auth, gateway, role=IdentityRole.RESEARCH_ADMIN)
    client = _market_client(configured_feed, auth)
    response = client.get("/forge/v1/markets/ZZZZZZ", headers=_bearer(token))
    assert response.status_code == 404
    body = response.json()
    assert body["outcome"] == "UNKNOWN_INSTRUMENT"
    assert body["code"] == "UNKNOWN_INSTRUMENT"


def test_registered_but_unconfigured_is_not_configured(feed, auth, gateway):
    """XAUUSD is in the registry but has no configured feed -> NOT_CONFIGURED."""
    token, _ = _issue(auth, gateway, role=IdentityRole.RESEARCH_ADMIN)
    client = _market_client(feed, auth)
    response = client.get("/forge/v1/markets/XAUUSD", headers=_bearer(token))
    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "OK"
    market = body["market"]
    assert market["instrument_id"] == "XAUUSD"
    assert market["state"] == "NOT_CONFIGURED"
    assert market["provider"] is None
    assert market["last_price"] is None


# ---------------------------------------------------------------------------
# D — Authorized bar retrieval (M5/H1 only, bounded window, limit 1..500)
# ---------------------------------------------------------------------------


def test_bars_return_canonical_summaries_with_provider_provenance(
    configured_feed, auth, gateway
):
    token, _ = _issue(auth, gateway, role=IdentityRole.RESEARCH_ADMIN)
    client = _market_client(configured_feed, auth)
    response = client.get(
        "/forge/v1/markets/XAUUSD/bars?timeframe=M5", headers=_bearer(token)
    )
    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "OK"
    assert body["instrument_id"] == "XAUUSD"
    assert body["timeframe"] == "M5"
    assert body["count"] == 6
    for bar in body["bars"]:
        assert bar["instrument_id"] == "XAUUSD"
        assert bar["timeframe"] == "M5"
        assert bar["provider"] == "twelvedata"
        assert bar["provenance"] == "SOURCE_SLICE"
        assert "open_time" in bar and "close_time" in bar
        assert bar["open"] and bar["high"] and bar["low"] and bar["close"]
        assert bar["finality"] in ("FINAL", "NONFINAL")
        assert "source_timestamp" in bar
        # Raw provider payload keys never appear.
        assert "symbol" not in bar
        assert "datetime" not in bar


def test_bars_admit_only_m5_and_h1(configured_feed, auth, gateway):
    token, _ = _issue(auth, gateway, role=IdentityRole.RESEARCH_ADMIN)
    client = _market_client(configured_feed, auth)
    for bad in ("M1", "M15", "H4", "D1", "W1"):
        response = client.get(
            f"/forge/v1/markets/XAUUSD/bars?timeframe={bad}", headers=_bearer(token)
        )
        assert response.status_code == 422
        assert response.json()["outcome"] == "UNADMITTED_RESOLUTION"


def test_m5_and_h1_are_admitted(configured_feed, auth, gateway):
    token, _ = _issue(auth, gateway, role=IdentityRole.RESEARCH_ADMIN)
    client = _market_client(configured_feed, auth)
    for tf in ADMITTED_TIMEFRAMES:
        response = client.get(
            f"/forge/v1/markets/XAUUSD/bars?timeframe={tf}", headers=_bearer(token)
        )
        assert response.status_code == 200, tf


def test_bars_window_too_large_is_refused(configured_feed, auth, gateway):
    token, _ = _issue(auth, gateway, role=IdentityRole.RESEARCH_ADMIN)
    client = _market_client(configured_feed, auth)
    start = NOW - FIVE_YEARS_PLUS
    response = client.get(
        "/forge/v1/markets/XAUUSD/bars",
        params={"timeframe": "M5", "start": start.isoformat(), "end": NOW.isoformat()},
        headers=_bearer(token),
    )
    assert response.status_code == 422
    assert response.json()["outcome"] == "WINDOW_TOO_LARGE"


def test_bars_limit_bounded_1_to_500(configured_feed, auth, gateway):
    token, _ = _issue(auth, gateway, role=IdentityRole.RESEARCH_ADMIN)
    client = _market_client(configured_feed, auth)
    response = client.get(
        "/forge/v1/markets/XAUUSD/bars?timeframe=M5&limit=0", headers=_bearer(token)
    )
    assert response.status_code == 422
    response = client.get(
        "/forge/v1/markets/XAUUSD/bars?timeframe=M5&limit=501", headers=_bearer(token)
    )
    assert response.status_code == 422


def test_bars_honors_start_end_bounds(configured_feed, auth, gateway):
    token, _ = _issue(auth, gateway, role=IdentityRole.RESEARCH_ADMIN)
    client = _market_client(configured_feed, auth)
    # Only the first two candles fall in [00:00, 00:10).
    end = START + timedelta(minutes=10)
    response = client.get(
        "/forge/v1/markets/XAUUSD/bars",
        params={"timeframe": "M5", "start": START.isoformat(), "end": end.isoformat()},
        headers=_bearer(token),
    )
    assert response.status_code == 200
    assert response.json()["count"] == 2


# ---------------------------------------------------------------------------
# E — Provider provenance (bar.provider reflects configured provider only)
# ---------------------------------------------------------------------------


def test_bar_provider_is_configured_provider_not_raw_payload(
    configured_feed, auth, gateway
):
    token, _ = _issue(auth, gateway, role=IdentityRole.RESEARCH_ADMIN)
    client = _market_client(configured_feed, auth)
    response = client.get(
        "/forge/v1/markets/XAUUSD/bars?timeframe=M5", headers=_bearer(token)
    )
    assert response.status_code == 200
    body = response.json()
    assert all(bar["provider"] == "twelvedata" for bar in body["bars"])
    serialized = response.text
    assert "XAU/USD" not in serialized
    assert "source_symbol" not in serialized


# ---------------------------------------------------------------------------
# F — Session alignment & freshness; readiness is anonymous
# ---------------------------------------------------------------------------


def test_readiness_is_anonymous(feed, auth):
    """No credential required for /markets/readiness."""
    client = _market_client(feed, auth)
    response = client.get("/forge/v1/markets/readiness")
    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "OK"
    assert body["service"] == "market_data"
    assert "status" in body
    assert "instruments" in body
    assert "summary" in body
    assert "note" in body


def test_readiness_reports_not_configured_without_feed(feed, auth):
    client = _market_client(feed, auth)
    response = client.get("/forge/v1/markets/readiness")
    assert response.status_code == 200
    assert response.json()["status"] == "NOT_CONFIGURED"


def test_readiness_reports_observed_status_after_ingest(
    configured_feed, auth, gateway
):
    token, _ = _issue(auth, gateway, role=IdentityRole.RESEARCH_ADMIN)
    client = _market_client(configured_feed, auth)
    # BA-54 §3D: a fixture observation set is available and serves, but it is
    # NOT a qualified live feed.  Data availability and qualification are
    # separate axes, and only a live observation can reach READY.
    response = client.get("/forge/v1/markets/XAUUSD", headers=_bearer(token))
    assert response.status_code == 200
    market = response.json()["market"]
    assert market["state"] == "CONFIGURED_NOT_QUALIFIED"
    assert market["qualification"]["data_available"] is True
    assert market["qualification"]["provider_configured"] is True
    assert market["qualification"]["provider_qualified"] is False
    assert market["qualification"]["qualified_for_current_intelligence"] is False
    assert market["data_is_synthetic"] is True


def test_freshness_classification(configured_feed, auth, gateway):
    token, _ = _issue(auth, gateway, role=IdentityRole.RESEARCH_ADMIN)
    client = _market_client(configured_feed, auth)
    response = client.get("/forge/v1/markets/XAUUSD", headers=_bearer(token))
    assert response.status_code == 200
    market = response.json()["market"]
    assert market["freshness"] in (
        "FRESH",
        "STALE",
        "FORMING",
        "NO_OBSERVATION",
        "UNKNOWN",
    )
    assert market["session_state"] in ("OPEN", "CLOSED", None)


# ---------------------------------------------------------------------------
# G — Bar-finality preservation (forming bar never reported as final)
# ---------------------------------------------------------------------------


def test_forming_bar_is_not_reported_as_final(feed, auth, gateway):
    """A bar whose close is after the cutoff must be NONFINAL.

    Even if the provider hint says FINAL, the kernel's cutoff decides.
    """
    forming = _candle(
        0,
        close_price=Decimal("2385.50"),
        source_offset=3,
        finality_hint="FINAL",  # provider hint must NOT override the cutoff
    )
    # Set the clock so this bar's close (START + 5min) is after it -> NONFINAL.
    cutoff_feed = MarketDataFeed(
        build_ingest_registry(), clock=lambda: START + timedelta(minutes=2)
    )
    provider = _StubProvider("twelvedata", candles=[forming])
    cutoff_feed.configure_feed("twelvedata", provider, ["XAUUSD"])
    cutoff_feed.ingest_window(
        "XAUUSD", "M5", START, START + timedelta(minutes=10), provenance=ProvenanceKind.SOURCE_SLICE
    )
    token, _ = _issue(auth, gateway, role=IdentityRole.RESEARCH_ADMIN)
    client = _market_client(cutoff_feed, auth)
    response = client.get(
        "/forge/v1/markets/XAUUSD/bars?timeframe=M5", headers=_bearer(token)
    )
    assert response.status_code == 200
    for bar in response.json()["bars"]:
        assert bar["finality"] == "NONFINAL", bar


# ---------------------------------------------------------------------------
# H — Delayed-feed labeling and missing-data handling
# ---------------------------------------------------------------------------


def test_unavailable_when_no_bars(feed, auth, gateway):
    """Configured provider returned no bars -> UNAVAILABLE."""
    token, _ = _issue(auth, gateway, role=IdentityRole.RESEARCH_ADMIN)
    provider = _StubProvider("twelvedata", candles=[])
    feed.configure_feed("twelvedata", provider, ["XAUUSD"])
    feed.ingest_window(
        "XAUUSD", "M5", START, START + timedelta(hours=1), provenance=ProvenanceKind.SOURCE_SLICE
    )
    client = _market_client(feed, auth)
    response = client.get("/forge/v1/markets/XAUUSD", headers=_bearer(token))
    assert response.status_code == 200
    assert response.json()["market"]["state"] == "UNAVAILABLE"
    assert response.json()["market"]["last_price"] is None


# ---------------------------------------------------------------------------
# I — Provider-failure handling (PROVIDER_FAILURE, no crash, no raw body)
# ---------------------------------------------------------------------------


def test_provider_exception_maps_to_provider_failure(feed, auth, gateway):
    token, _ = _issue(auth, gateway, role=IdentityRole.RESEARCH_ADMIN)
    boom = RuntimeError("provider exploded")
    provider = _StubProvider("twelvedata", error=boom)
    feed.configure_feed("twelvedata", provider, ["XAUUSD"])
    # Ingestion triggers the provider failure; it is observed, never hidden.
    with pytest.raises(RuntimeError, match="provider exploded"):
        feed.ingest_window(
            "XAUUSD", "M5", START, START + timedelta(hours=1),
            provenance=ProvenanceKind.SOURCE_SLICE,
        )
    # Health now reflects PROVIDER_FAILURE.
    assert feed.instrument_state("XAUUSD")[
        "state"
    ] == MarketState.PROVIDER_FAILURE.value
    # Through HTTP, the instrument view shows the failure state with no raw error.
    client = _market_client(feed, auth)
    response = client.get("/forge/v1/markets/XAUUSD", headers=_bearer(token))
    assert response.status_code == 200
    assert response.json()[
        "market"
    ]["state"] == MarketState.PROVIDER_FAILURE.value
    serialized = response.text
    assert "provider exploded" not in serialized
    assert "RuntimeError" not in serialized
    assert "traceback" not in serialized.lower()


# ---------------------------------------------------------------------------
# J — Unauthorized requests refused (401/403 envelopes, no secret leakage)
# ---------------------------------------------------------------------------


def test_no_credential_or_secret_echoed_in_error_bodies(configured_feed, auth, gateway):
    token, _ = _issue(auth, gateway, role=IdentityRole.RESEARCH_ADMIN)
    client = _market_client(configured_feed, auth)
    # 401
    body401 = client.get("/forge/v1/markets", headers={}).json()
    serialized_401 = json.dumps(body401)
    assert token not in serialized_401
    assert "Bearer" not in serialized_401
    assert "Authorization" not in serialized_401
    # 403
    user_token, _ = _issue(auth, gateway, role=IdentityRole.USER)
    body403 = client.get("/forge/v1/markets", headers=_bearer(user_token)).json()
    serialized_403 = json.dumps(body403)
    assert user_token not in serialized_403


# ---------------------------------------------------------------------------
# K — No secrets in consumer payloads (200 responses too)
# ---------------------------------------------------------------------------


def test_success_payload_contains_no_secrets(configured_feed, auth, gateway):
    token, _ = _issue(auth, gateway, role=IdentityRole.RESEARCH_ADMIN)
    client = _market_client(configured_feed, auth)
    serialized = json.dumps(
        client.get("/forge/v1/markets/XAUUSD", headers=_bearer(token)).json()
    )
    assert token not in serialized
    assert "sk_" not in serialized
    assert "api_key" not in serialized.lower()
    serialized_bars = json.dumps(
        client.get(
            "/forge/v1/markets/XAUUSD/bars?timeframe=M5", headers=_bearer(token)
        ).json()
    )
    assert token not in serialized_bars


# ---------------------------------------------------------------------------
# L — BA-52: /ask/session/verify session verification (revalidation, expiry, revocation)
# ---------------------------------------------------------------------------


@pytest.fixture
def bundle():
    return build_offline_bundle()


def test_session_verify_accepts_valid_dev_token(bundle):
    client = _ask_client(bundle)
    response = client.get(
        "/forge/v1/ask/session/verify", headers=_bearer(bundle.dev_token)
    )
    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "SESSION_VALID"
    assert body["authenticated"] is True
    assert body["session_id"]
    assert "corpus.read.member" in body["capabilities"]


def test_session_verify_rejects_invalid_token(bundle):
    client = _ask_client(bundle)
    response = client.get(
        "/forge/v1/ask/session/verify", headers=_bearer("not-a-real-session")
    )
    assert response.status_code == 401
    assert response.json()["outcome"] == "SESSION_INVALID"


def test_session_verify_rejects_revoked_session(bundle):
    """Restored sessions are revalidated; a revoked credential cannot unlock."""
    user_token, session_id = _issue(
        bundle.authentication, bundle.store, role=IdentityRole.USER, ttl_minutes=30
    )
    # USER role has no corpus.read.member, but /ask/session/verify only needs authentication.
    client = _ask_client(bundle)
    before = client.get(
        "/forge/v1/ask/session/verify", headers=_bearer(user_token)
    )
    assert before.status_code == 200
    assert before.json()["session_id"] == session_id

    bundle.authentication.revoke_session(session_id)
    after = client.get(
        "/forge/v1/ask/session/verify", headers=_bearer(user_token)
    )
    assert after.status_code == 401
    assert after.json()["outcome"] == "SESSION_INVALID"


def test_session_verify_rejects_expired_session(bundle):
    """Expired credentials are refused; no arbitrary nonempty token unlocks."""
    from app.forge.identity import ForgeUser

    user = ForgeUser.create(
        roles=frozenset({IdentityRole.RESEARCH_ADMIN})
    )
    bundle.store.create_user(user)
    # Expired at issuance (ttl in the past).
    issued = bundle.authentication.open_session(user, ttl=timedelta(minutes=-1))
    response = _ask_client(bundle).get(
        "/forge/v1/ask/session/verify", headers=_bearer(issued.bearer_token)
    )
    assert response.status_code == 401
    assert response.json()["outcome"] == "SESSION_INVALID"


def test_logout_aborts_pending_state(bundle):
    """Revoking a session invalidates all pending/restored use of its token."""
    user_token, session_id = _issue(
        bundle.authentication, bundle.store, role=IdentityRole.RESEARCH_ADMIN
    )
    client = _ask_client(bundle)
    assert (
        client.get("/forge/v1/ask/session/verify", headers=_bearer(user_token)).status_code
        == 200
    )

    bundle.authentication.revoke_session(session_id)

    # Every subsequent request with the revoked token is refused.
    assert client.get("/forge/v1/ask/session/verify", headers=_bearer(user_token)).status_code == 401
    assert (
        client.post(
            "/forge/v1/ask", json={"query": "ping"}, headers=_bearer(user_token)
        ).status_code
        == 401
    )
