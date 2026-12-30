"""BA-60 provider-scoped service, replay cursor and HTTP integration tests."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests._ba60_fixtures import cutoff, make_series
from app.forge.service.ask_routes import create_ask_router
from app.forge.service.app_composition import build_app_composition
from app.forge.service.gold_calendar import H1_DELTA, NY, UTC, expected_h1_slots
from app.forge.service.gold_structure import GoldStructureService
from app.forge.service.market_routes import create_market_router
from app.forge.service.observation_store import (
    InMemoryObservationStore,
    ObservationRecord,
    observation_identity,
)

UTC_TZ = timezone.utc


def ny(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=NY).astimezone(UTC_TZ)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC_TZ).isoformat().replace("+00:00", "Z")


def _observation(record, *, provider: str | None = None) -> ObservationRecord:
    provider_id = provider or record.provider_id
    opened = _iso(record.open_time)
    closed = _iso(record.close_time)
    identity = observation_identity(
        instrument_id="XAUUSD",
        provider_id=provider_id,
        timeframe="H1",
        open_time=opened,
        revision=1,
    )
    digest = hashlib.sha256(
        f"{provider_id}|{opened}|{closed}|{record.open_price}|{record.high_price}|"
        f"{record.low_price}|{record.close_price}".encode("utf-8")
    ).hexdigest()
    return ObservationRecord(
        observation_id=identity,
        instrument_id="XAUUSD",
        provider_id=provider_id,
        timeframe="H1",
        open_time=opened,
        close_time=closed,
        open_price=record.open_price,
        high_price=record.high_price,
        low_price=record.low_price,
        close_price=record.close_price,
        volume="0",
        finality="FINAL",
        revision=1,
        provenance_class="FIXTURE_REPLAY",
        source_identity=f"test:{provider_id}",
        source_digest=digest,
        quality_flags=(),
        observed_as_of="",
        ingested_at="",
    )


@pytest.fixture(scope="module")
def dukascopy_obs():
    records = make_series(
        datetime(2025, 5, 1, tzinfo=UTC_TZ),
        datetime(2026, 3, 10, tzinfo=UTC_TZ),
        provider="dukascopy",
    )
    return [_observation(record) for record in records]


@pytest.fixture(scope="module")
def mt5_obs():
    records = make_series(
        datetime(2025, 5, 1, tzinfo=UTC_TZ),
        datetime(2026, 3, 10, tzinfo=UTC_TZ),
        provider="mt5_xauusd_pro",
        default_low="5000.00",
        default_high="5010.00",
    )
    return [_observation(record) for record in records]


def _store(records) -> InMemoryObservationStore:
    store = InMemoryObservationStore()
    for record in records:
        store.ingest(record)
    return store


# ---------------------------------------------------------------------------
# GoldStructureService: cutoff-by-cutoff completed bars and replay cursor
# ---------------------------------------------------------------------------


def test_ba60_s1_sole_provider_auto_selected_and_latest_close_default(dukascopy_obs):
    store = _store(dukascopy_obs)
    service = GoldStructureService(store)
    latest_close = max(record.close_time for record in dukascopy_obs)
    out = service.compute()
    assert out["status"] == "AVAILABLE"
    assert out["provider"] == "dukascopy"
    assert out["available_providers"] == ["dukascopy"]
    assert out["cutoff"] == latest_close
    assert out["evaluation_bar"]["close_time"] == latest_close
    assert out["replay_cursor"]["provider"] == "dukascopy"
    assert out["replay_cursor"]["next_eval_close"] is None
    assert out["replay_cursor"]["evaluation_bar"]["close_time"] == latest_close
    assert out["levels"]


def test_ba60_s2_mid_bar_cutoff_excludes_uncompleted_bar_and_cursor_is_completed(
    dukascopy_obs,
):
    store = _store(dukascopy_obs)
    service = GoldStructureService(store)
    # 21:30Z is inside the 21:00Z-22:00Z H1 bar; last completed bar is 20:00-21:00.
    out = service.compute(as_of=cutoff("2026-02-10T21:30:00Z"))
    assert out["status"] == "AVAILABLE"
    assert out["cutoff"] == "2026-02-10T21:30:00Z"
    assert out["evaluation_bar"]["open_time"] == "2026-02-10T20:00:00Z"
    assert out["evaluation_bar"]["close_time"] == "2026-02-10T21:00:00Z"
    assert out["evaluation_bar"]["close_time"] <= out["cutoff"]
    cursor = out["replay_cursor"]
    assert cursor["cutoff"] == "2026-02-10T21:30:00Z"
    assert cursor["evaluation_bar"] == {
        "open_time": "2026-02-10T20:00:00Z",
        "close_time": "2026-02-10T21:00:00Z",
    }
    assert cursor["previous_eval_close"] == "2026-02-10T20:00:00Z"
    assert cursor["next_eval_close"] == "2026-02-10T22:00:00Z"
    assert out["state"] == "LOCKED"
    assert out["layers"]["L1"]["session_date"] == "2026-02-10"
    assert "cutoff 2026-02-10T21:30:00Z" in out["source_note"]
    assert "2026-02-10T20:00:00Z" in out["source_note"]
    assert "cutoff 2026-02-10T21:30:00Z" in out["source_note"]
    # The uncompleted 21:00 bar is not part of the evaluated window.
    assert ".. 2026-02-10T21:00:00Z" not in out["source_note"]

    # Exact close cutoff includes the bar.
    exact = service.compute(as_of=cutoff("2026-02-10T21:00:00Z"))
    assert exact["evaluation_bar"]["open_time"] == "2026-02-10T20:00:00Z"
    assert exact["evaluation_bar"]["close_time"] == "2026-02-10T21:00:00Z"
    assert exact["replay_cursor"]["evaluation_bar"] == {
        "open_time": "2026-02-10T20:00:00Z",
        "close_time": "2026-02-10T21:00:00Z",
    }


def test_ba60_s3_unfinished_asian_cutoff_building_and_early_unavailable(dukascopy_obs):
    store = _store(dukascopy_obs)
    service = GoldStructureService(store)
    # Monday 2026-02-09 00:00 NY: inside the Asian session.
    out = service.compute(as_of=ny(2026, 2, 9, 0))
    assert out["status"] == "AVAILABLE"
    assert out["state"] == "BUILDING"
    assert out["layers"]["L1"]["status"] == "BUILDING"
    assert out["layers"]["L1"]["building_session"]["provisional"] is True
    assert out["evaluation_bar"]["close_time"] <= out["cutoff"]

    early = service.compute(as_of=cutoff("2025-05-01T00:30:00Z"))
    assert early["status"] == "UNAVAILABLE"
    assert early["reason"] == "NO_COMPLETED_H1_BARS_BY_CUTOFF"
    assert early["replay_cursor"] is None
    assert early["layers"]["L1"]["status"] == "UNAVAILABLE"


def test_ba60_s4_provider_selection_and_isolation(dukascopy_obs, mt5_obs):
    store = _store(dukascopy_obs)
    for record in mt5_obs:
        store.ingest(record)
    service = GoldStructureService(store)
    when = ny(2026, 2, 10, 16)

    selection = service.compute(as_of=when)
    assert selection["status"] == "UNAVAILABLE"
    assert selection["reason"] == "PROVIDER_SELECTION_REQUIRED"
    assert selection["available_providers"] == ["dukascopy", "mt5_xauusd_pro"]
    assert selection["provider"] is None

    duke = service.compute(as_of=when, provider="dukascopy")
    assert duke["status"] == "AVAILABLE"
    assert duke["provider"] == "dukascopy"
    assert duke["layers"]["L1"]["asian_range"] == {
        "high": "4310.00",
        "low": "4300.00",
        "mid": "4305.00",
        "size": "10.00",
    }
    assert all(float(level["price"]) < 4500.0 for level in duke["levels"])

    broker = service.compute(as_of=when, provider="mt5_xauusd_pro")
    assert broker["status"] == "AVAILABLE"
    assert broker["provider"] == "mt5_xauusd_pro"
    assert broker["layers"]["L1"]["asian_range"] == {
        "high": "5010.00",
        "low": "5000.00",
        "mid": "5005.00",
        "size": "10.00",
    }
    assert any(level["price"] == "5010.00" for level in broker["levels"])

    missing = service.compute(as_of=when, provider="another_provider")
    assert missing["status"] == "UNAVAILABLE"
    assert missing["reason"] == "PROVIDER_NOT_AVAILABLE"
    assert missing["available_providers"] == ["dukascopy", "mt5_xauusd_pro"]


# ---------------------------------------------------------------------------
# HTTP surface through the real development composition (shared context)
# ---------------------------------------------------------------------------


def test_ba60_s5_http_structure_bars_and_historical_ask_share_cutoff_context(
    dukascopy_obs, mt5_obs
):
    composition = build_app_composition(profile="DEVELOPMENT", environ={})
    assert composition.dev_token
    assert composition.gold_structure is not None
    assert isinstance(composition.observations, InMemoryObservationStore)
    for record in dukascopy_obs:
        composition.observations.ingest(record)

    app = FastAPI()
    app.include_router(
        create_market_router(
            feed=composition.feed,
            authentication=composition.ask.authentication,
            structure=composition.gold_structure,
        )
    )
    app.include_router(create_ask_router(bundle=composition.ask))
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {composition.dev_token}"}
    when = "2026-02-10T21:30:00Z"

    # Structure endpoint: sole provider auto-selected, completed-by-cutoff.
    structure_response = client.get(
        "/forge/v1/markets/XAUUSD/structure",
        params={"as_of": when},
        headers=headers,
    )
    assert structure_response.status_code == 200
    body = structure_response.json()
    assert body["outcome"] == "OK"
    structure = body["structure"]
    assert structure["contract"] == "BA60_GOLD_STRUCTURE_V1"
    assert structure["status"] == "AVAILABLE"
    assert structure["provider"] == "dukascopy"
    assert structure["cutoff"] == when
    assert structure["evaluation_bar"]["close_time"] == "2026-02-10T21:00:00Z"
    assert structure["state"] == "LOCKED"
    assert structure["layers"]["L1"]["asian_range"]["high"] == "4310.00"
    assert structure["replay_cursor"]["next_eval_close"] == "2026-02-10T22:00:00Z"
    assert structure["monday_london_range"]["status"] == "UNAVAILABLE"
    assert structure["monday_london_range"]["canonical_gap"] == "GAP-2"
    assert structure["calculation_requirements"]["h1_sufficient"]
    assert structure["calculation_requirements"]["m5_required_not_evaluated"]
    assert all("level_id" in level and "price" in level for level in structure["levels"])

    # Historical Ask uses the same composition provider closure and cutoff.
    ask_response = client.post(
        "/forge/v1/ask",
        json={
            "query": "What was Gold's Asian range at this time?",
            "instrument_id": "XAUUSD",
            "provider": "dukascopy",
            "as_of": when,
        },
        headers=headers,
    )
    assert ask_response.status_code == 200
    ask_body = ask_response.json()
    assert ask_body["outcome"] == "ANSWER"
    data = ask_body["data"]
    assert data["route_id"] == "historical-gold-state-offline"
    assert data["as_of"] == when
    assert data["historical_state"]["provider"] == "dukascopy"
    assert data["historical_state"]["evaluation_bar"]["close_time"] == "2026-02-10T21:00:00Z"
    claim_text = " ".join(claim["text"] for claim in data["claims"])
    assert "4300.00" in claim_text and "4310.00" in claim_text
    assert "L1-T1" in claim_text

    # Bars endpoint: completed-by-cutoff and provider-scoped.
    bars_response = client.get(
        "/forge/v1/markets/XAUUSD/bars",
        params={
            "timeframe": "H1",
            "provider": "dukascopy",
            "as_of": when,
            "limit": 5,
        },
        headers=headers,
    )
    assert bars_response.status_code == 200
    bars_body = bars_response.json()
    assert bars_body["outcome"] == "OK"
    assert bars_body["provider"] == "dukascopy"
    assert bars_body["available_providers"] == ["dukascopy"]
    assert bars_body["cutoff"] == when
    assert bars_body["count"] == 5
    assert {bar["provider"] for bar in bars_body["bars"]} == {"dukascopy"}
    assert bars_body["bars"][-1]["open_time"] == "2026-02-10T20:00:00Z"
    assert bars_body["bars"][-1]["close_time"] == "2026-02-10T21:00:00Z"
    assert all(bar["close_time"] <= when for bar in bars_body["bars"])

    # Ingest a second provider after startup.  No silent provider mixing:
    for record in mt5_obs:
        composition.observations.ingest(record)

    mixed_structure = client.get(
        "/forge/v1/markets/XAUUSD/structure",
        params={"as_of": when},
        headers=headers,
    )
    assert mixed_structure.status_code == 200
    mixed = mixed_structure.json()["structure"]
    assert mixed["status"] == "UNAVAILABLE"
    assert mixed["reason"] == "PROVIDER_SELECTION_REQUIRED"
    assert mixed["available_providers"] == ["dukascopy", "mt5_xauusd_pro"]

    mixed_bars = client.get(
        "/forge/v1/markets/XAUUSD/bars",
        params={"timeframe": "H1", "as_of": when},
        headers=headers,
    )
    assert mixed_bars.status_code == 409
    assert mixed_bars.json()["code"] == "PROVIDER_SELECTION_REQUIRED"
    assert mixed_bars.json()["available_providers"] == ["dukascopy", "mt5_xauusd_pro"]

    # Historical Ask without provider also fails closed on multiple providers.
    ask_selection = client.post(
        "/forge/v1/ask",
        json={
            "query": "What was Gold's Asian range at this time?",
            "instrument_id": "XAUUSD",
            "as_of": when,
        },
        headers=headers,
    )
    assert ask_selection.status_code == 200
    assert ask_selection.json()["outcome"] == "REFUSAL"
    assert ask_selection.json()["data"]["code"] == "PROVIDER_SELECTION_REQUIRED"

    # Explicit broker provider returns broker prices only, never Dukascopy.
    broker_structure = client.get(
        "/forge/v1/markets/XAUUSD/structure",
        params={"as_of": when, "provider": "mt5_xauusd_pro"},
        headers=headers,
    )
    assert broker_structure.status_code == 200
    broker = broker_structure.json()["structure"]
    assert broker["status"] == "AVAILABLE"
    assert broker["provider"] == "mt5_xauusd_pro"
    assert broker["layers"]["L1"]["asian_range"]["high"] == "5010.00"
    assert any(level["price"] == "5010.00" for level in broker["levels"])

    broker_bars = client.get(
        "/forge/v1/markets/XAUUSD/bars",
        params={
            "timeframe": "H1",
            "provider": "mt5_xauusd_pro",
            "as_of": when,
            "limit": 3,
        },
        headers=headers,
    )
    assert broker_bars.status_code == 200
    broker_body = broker_bars.json()
    assert broker_body["provider"] == "mt5_xauusd_pro"
    assert {bar["provider"] for bar in broker_body["bars"]} == {"mt5_xauusd_pro"}
    assert broker_body["bars"][-1]["close"] == "5005.00"
    assert all(bar["close_time"] <= when for bar in broker_body["bars"])

    # Early cutoff returns no bars, not future data.
    early_bars = client.get(
        "/forge/v1/markets/XAUUSD/bars",
        params={
            "timeframe": "H1",
            "provider": "dukascopy",
            "as_of": "2025-05-01T00:30:00Z",
        },
        headers=headers,
    )
    assert early_bars.status_code == 200
    early_body = early_bars.json()
    assert early_body["count"] == 0
    assert early_body["bars"] == []
