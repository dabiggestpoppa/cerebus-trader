"""BA-60 Phase 4 historical Ask CEREBUS tests."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests._ba60_fixtures import make_series, structure_at
from app.forge.ask_cerebus.historical_state import (
    CAPABILITIES,
    GOLD_MODEL_IDS,
    detect_historical_capability,
    detect_unsupported_historical_question,
    resolve_historical_state,
)
from app.forge.ask_cerebus.interpreter.entities import (
    model_ids,
    resolve_entities,
    unknown_model_ids,
)
from app.forge.ask_cerebus.composition import build_bundle
from app.forge.ask_cerebus.corpus_composition import CorpusMode, build_corpus
from app.forge.service.ask_routes import ASK_CONTRACT, create_ask_router
from app.forge.service.gold_calendar import (
    H1_DELTA,
    NY,
    UTC,
    asian_session_date_for_bar,
    expected_h1_slots,
    monday_range_week_key,
)

UTC_TZ = timezone.utc


def ny(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=NY).astimezone(UTC_TZ)


@pytest.fixture(scope="module")
def normal_structure():
    records = make_series(
        datetime(2025, 5, 1, tzinfo=UTC_TZ),
        datetime(2026, 3, 10, tzinfo=UTC_TZ),
    )
    return structure_at(records, ny(2026, 2, 10, 16))


@pytest.fixture(scope="module")
def normal_context(normal_structure):
    return {
        "instrument_id": "XAUUSD",
        "provider": "dukascopy",
        "as_of": normal_structure["cutoff"],
    }


def ask(query, structure, context):
    return resolve_historical_state(
        query,
        context,
        lambda **kwargs: structure,
    )


# ---------------------------------------------------------------------------
# Six historical-state capabilities with real values and citations
# ---------------------------------------------------------------------------


def test_ba60_a1_detected_capabilities_and_questions(normal_structure, normal_context):
    questions = {
        "asian_range": "What was Gold's Asian range at this time?",
        "weekly_tier": "Which weekly tier was active?",
        "structural_levels": "What structural levels were available?",
        "model_conditions": "Which model conditions had been satisfied?",
        "rekey": "Was a rekey confirmed or still developing?",
        "missing_data": "What data or evidence was missing?",
    }
    assert tuple(questions) == CAPABILITIES
    for capability, question in questions.items():
        assert detect_historical_capability(question) == capability
        result = ask(question, normal_structure, normal_context)
        assert result is not None
        assert result.outcome == "ANSWER", (capability, result.code)
        payload = result.payload
        assert payload["outcome"] == "ANSWER"
        assert payload["route_id"] == "historical-gold-state-offline"
        assert payload["stage"] == "historical_state"
        assert payload["as_of"] == normal_structure["cutoff"] == "2026-02-10T21:00:00Z"
        meta = payload["historical_state"]
        assert meta["contract"] == "BA60_HISTORICAL_ASK_V1"
        assert meta["capability"] == capability
        assert meta["state_kind"] == "OBSERVED_HISTORICAL_STATE"
        assert meta["statistics_policy"] == "UNRATIFIED_STATISTICS_NOT_PROMOTED"
        assert meta["instrument_id"] == "XAUUSD"
        assert meta["provider"] == "dukascopy"
        assert meta["cutoff"] == "2026-02-10T21:00:00Z"
        assert meta["evaluation_bar"]["close_time"] == "2026-02-10T21:00:00Z"
        assert meta["model_ids"] == list(GOLD_MODEL_IDS)
        assert meta["canonical_model_id"] == "MOD.XAU.GAME.L1_L2_L3.V1"
        assert meta["unprefixed_model_id"] == "XAU.GAME.L1_L2_L3.V1"
        assert meta["context"] == {
            "as_of_requested": "2026-02-10T21:00:00Z",
            "provider_requested": "dukascopy",
            "instrument_id": "XAUUSD",
        }
        assert payload["citations"]
        citation_ids = [c["source_ref_id"] for c in payload["citations"]]
        assert "MOD.XAU.GAME.L1_L2_L3.V1" in citation_ids
        assert "XAU.GAME.L1_L2_L3.V1" in citation_ids
        assert "OBS:XAUUSD:H1:dukascopy" in citation_ids
        assert any(ref.endswith(".pine") for ref in citation_ids)
        assert any("/models/" in ref for ref in citation_ids)
        claim = payload["claims"][0]
        assert claim["claim_status"] == "OBSERVED_HISTORICAL_STATE"
        assert claim["source_refs"] == list(GOLD_MODEL_IDS)
        assert "not live data" in " ".join(payload["limitations"]).lower()


def test_ba60_a2_asian_weekly_levels_conditions_answers_have_actual_values(
    normal_structure, normal_context
):
    asian = ask("What was Gold's Asian range at this time?", normal_structure, normal_context)
    text = " ".join(c["text"] for c in asian.payload["claims"])
    assert "4300.00" in text and "4310.00" in text
    assert "session 2026-02-10" in text
    assert "L1-T1" in text and "NORMAL" in text
    assert "10.00" in asian.payload["sections"][0]["bullets"][0]

    weekly = ask("Which weekly tier was active?", normal_structure, normal_context)
    wtext = " ".join(c["text"] for c in weekly.payload["claims"])
    assert "W-T1" in wtext
    assert "2026-02-09" in wtext
    assert "4300.00–4310.00" in wtext
    assert "26/26" in " ".join(weekly.payload["sections"][0]["bullets"])
    assert "Monday London Range remains UNAVAILABLE" in " ".join(
        weekly.payload["sections"][0]["bullets"]
    )
    assert weekly.payload["facts"]["monday_range"]["status"] == "LOCKED"

    levels = ask("What structural levels were available?", normal_structure, normal_context)
    ltext = " ".join(c["text"] for c in levels.payload["claims"])
    assert "38 structural levels" in ltext
    assert levels.payload["facts"]["level_count"] == 38
    assert {
        key: len(value)
        for key, value in levels.payload["facts"]["levels_by_layer"].items()
    } == {"L1": 5, "L2": 7, "L3": 26}
    section_text = " ".join(levels.payload["sections"][0]["bullets"])
    assert "Asian High = 4310.00" in section_text
    assert "M1 68% = 4303.20" in section_text
    assert "Seed 25% = 4307.50" in section_text

    conditions = ask(
        "Which model conditions had been satisfied?", normal_structure, normal_context
    )
    ctext = " ".join(c["text"] for c in conditions.payload["claims"])
    assert "7 frozen model condition" in ctext
    for phrase in (
        "Asian session LOCKED",
        "Monday Range LOCKED",
        "Tuesday 15:00 NY checkpoint LOCKED",
        "D1-D3 seed LOCKED",
        "D2-D11 quarter prior LOCKED",
        "Full M1 LOCKED",
        "M2 Normal Reload AOI",
    ):
        assert phrase in ctext
    assert len(conditions.payload["facts"]["satisfied_conditions"]) == 7


def test_ba60_a2b_lookback_gaps_reported_as_incomplete_without_relative_claim():
    records = make_series(
        datetime(2025, 5, 1, tzinfo=UTC_TZ),
        datetime(2026, 3, 10, tzinfo=UTC_TZ),
    )
    records = [
        r for r in records if asian_session_date_for_bar(r.open_time) != date(2026, 1, 15)
    ]
    records = [
        r for r in records if monday_range_week_key(r.open_time) != date(2025, 12, 8)
    ]
    structure = structure_at(records, ny(2026, 2, 10, 16))
    assert structure["layers"]["L1"]["status"] == "INCOMPLETE"
    assert structure["layers"]["L1"]["reason"] == "ASIAN_RELATIVE_LOOKBACK_INCOMPLETE"
    context = {
        "instrument_id": "XAUUSD",
        "provider": "dukascopy",
        "as_of": structure["cutoff"],
    }
    asian = ask("What was Gold's Asian range at this time?", structure, context)
    assert asian.outcome == "ANSWER"
    claim = asian.payload["claims"][0]
    assert claim["epistemic_label"] == "INCOMPLETE_DATA"
    assert "20-session Asian relative lookback is not complete" in claim["text"]
    assert "relative state is not finalized" in claim["text"]
    assert "not a trade signal" in claim["text"]
    assert "2026-01-15" in claim["text"]
    bullets = " ".join(asian.payload["sections"][0]["bullets"])
    assert "sessions present 19/20" in bullets
    assert "missing required sessions (sample)" in bullets and "2026-01-15" in bullets

    missing = ask("What data or evidence was missing?", structure, context)
    assert missing.outcome == "ANSWER"
    bullets = " ".join(missing.payload["sections"][0]["bullets"])
    assert "20-session Asian relative lookback" in bullets
    assert "26 completed weekly ranges" in bullets
    assert "missing sessions 2026-01-15" in bullets
    assert "missing weeks 2025-12-08" in bullets
    assert "L1: INCOMPLETE — ASIAN_RELATIVE_LOOKBACK_INCOMPLETE" in bullets
    assert "L2: INCOMPLETE — WEEKLY_LOOKBACK_INCOMPLETE" in bullets


def test_ba60_a3_rekey_developing_and_confirmed_answers(normal_structure, normal_context):
    developing = ask(
        "Was a rekey confirmed or still developing?", normal_structure, normal_context
    )
    text = " ".join(c["text"] for c in developing.payload["claims"])
    assert "DEVELOPING, not confirmed" in text
    assert developing.payload["facts"]["rekey"]["state"] == "DEVELOPING"
    assert developing.payload["facts"]["rekey"]["source_state"] == "L3.M1"
    assert "source L3.M1" in " ".join(developing.payload["sections"][0]["bullets"])

    # Build a confirmed Seed Reload scenario at the selected cutoff.
    start = datetime(2025, 10, 1, tzinfo=UTC_TZ)

    def base_slot(slot):
        d = slot.astimezone(NY).date()
        if d in (
            datetime(2026, 1, 1).date(),
            datetime(2026, 1, 2).date(),
            datetime(2026, 1, 4).date(),
            datetime(2026, 1, 5).date(),
        ):
            return "100.00", "110.00", "105.00", "105.00"
        if d == datetime(2026, 1, 6).date():
            return "108.50", "114.00", "109.00", "113.00"
        return "4300.00", "4310.00", None, None

    jan7 = expected_h1_slots(ny(2026, 1, 7, 0), ny(2026, 1, 8, 0))
    visit_slot = jan7[2]

    def reload_slot(slot):
        if slot == visit_slot:
            return "104.00", "108.00", "106.00", "106.00"
        if slot >= jan7[3]:
            return "108.00", "112.00", "109.00", "110.00"
        if slot.astimezone(NY).date() == datetime(2026, 1, 7).date():
            return "108.50", "114.00", "109.00", "113.00"
        return base_slot(slot)

    confirm_slot = jan7[4]
    recs = make_series(start, confirm_slot + H1_DELTA, slot_fn=reload_slot)
    confirmed_structure = structure_at(recs, confirm_slot + H1_DELTA)
    confirmed_context = {
        "instrument_id": "XAUUSD",
        "provider": "dukascopy",
        "as_of": confirmed_structure["cutoff"],
    }
    confirmed = ask(
        "Was a rekey confirmed or still developing?", confirmed_structure, confirmed_context
    )
    ctext = " ".join(c["text"] for c in confirmed.payload["claims"])
    assert "CONFIRMED" in ctext
    assert confirmed.payload["facts"]["rekey"]["state"] == "CONFIRMED"
    assert confirmed.payload["facts"]["rekey"]["source_state"] == "L3.SEED_RELOAD"
    assert confirmed.payload["as_of"] == confirmed_structure["cutoff"]


def test_ba60_a4_missing_data_complete_and_incomplete_scenarios(normal_context, normal_structure):
    complete = ask("What data or evidence were missing?", normal_structure, normal_context)
    assert complete.outcome == "ANSWER"
    assert complete.payload["facts"]["missing_required_windows"] == []
    ctext = " ".join(c["text"] for c in complete.payload["claims"])
    assert "L1: LOCKED" in ctext and "L2: LOCKED" in ctext and "L3: LOCKED" in ctext
    assert "missing required window" not in ctext.lower()
    assert any("disclosed evidence not evaluated/missing" in b for b in complete.payload["sections"][0]["bullets"])

    # Incomplete-data scenario: 7/26 completed weekly ranges.
    short_records = make_series(
        datetime(2025, 12, 15, tzinfo=UTC_TZ),
        datetime(2026, 2, 15, tzinfo=UTC_TZ),
    )
    incomplete_structure = structure_at(short_records, ny(2026, 2, 10, 16))
    assert incomplete_structure["state"] == "INCOMPLETE"
    incomplete_context = {
        "instrument_id": "XAUUSD",
        "provider": "dukascopy",
        "as_of": incomplete_structure["cutoff"],
    }
    missing = ask(
        "What data or evidence were missing?", incomplete_structure, incomplete_context
    )
    assert missing.outcome == "ANSWER"
    mtext = " ".join(c["text"] for c in missing.payload["claims"])
    assert "L2: INCOMPLETE — WEEKLY_LOOKBACK_INCOMPLETE" in mtext
    section_text = " ".join(missing.payload["sections"][0]["bullets"])
    assert "7/26" in section_text
    assert "missing required window L2 · 26 completed weekly ranges: complete weeks 7/26" in section_text
    assert missing.payload["historical_state"]["structure_state"] == "INCOMPLETE"

    weekly = ask("Which weekly tier was active?", incomplete_structure, incomplete_context)
    assert weekly.outcome == "ANSWER"
    wtext = " ".join(c["text"] for c in weekly.payload["claims"])
    assert "W-T1" in wtext
    assert "lookback is INCOMPLETE (7/26 completed weeks)" in wtext
    assert "no pace claim is made" in wtext
    assert weekly.payload["facts"]["tier"] == "W-T1"


def test_ba60_a5_missing_data_answers_even_when_structure_unavailable():
    early_records = make_series(
        datetime(2025, 5, 1, tzinfo=UTC_TZ),
        datetime(2025, 5, 10, tzinfo=UTC_TZ),
    )
    unavailable = structure_at(early_records, datetime(2025, 5, 1, 0, 30, tzinfo=UTC_TZ))
    assert unavailable["status"] == "UNAVAILABLE"
    context = {
        "instrument_id": "XAUUSD",
        "provider": "dukascopy",
        "as_of": "2025-05-01T00:30:00Z",
    }
    missing = ask("What data or evidence were missing?", unavailable, context)
    assert missing.outcome == "ANSWER"
    mtext = " ".join(c["text"] for c in missing.payload["claims"])
    assert "NO_COMPLETED_H1_BARS_BY_CUTOFF" in mtext
    assert missing.payload["historical_state"]["structure_status"] == "UNAVAILABLE"
    section_text = " ".join(missing.payload["sections"][0]["bullets"])
    assert "structure UNAVAILABLE: NO_COMPLETED_H1_BARS_BY_CUTOFF" in section_text
    assert any("Monday London Range is unavailable" in item for item in missing.payload["limitations"])

    asian = ask("What was Gold's Asian range at this time?", unavailable, context)
    assert asian.outcome == "REFUSAL"
    assert asian.code == "NO_COMPLETED_H1_BARS_BY_CUTOFF"
    assert asian.payload["outcome"] == "REFUSAL"
    assert asian.payload["claims"] == []
    assert asian.payload["citations"] == []
    assert asian.payload["historical_state"]["statistics_policy"] == "UNRATIFIED_STATISTICS_NOT_PROMOTED"


# ---------------------------------------------------------------------------
# Fail-closed refusals, statistics separation, context validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "query, expected_code",
    [
        ("What was Gold's win rate at this time?", "UNRATIFIED_HISTORICAL_STATISTIC"),
        ("What was the probability of continuation at this time?", "UNRATIFIED_HISTORICAL_STATISTIC"),
        ("What was the Monday London Range at this time?", "CANONICAL_GAP_LONDON_MLR"),
        ("Should I buy Gold at this time?", "HISTORICAL_ADVICE_OR_FORECAST_UNSUPPORTED"),
        ("Will Gold rise in the replay?", "HISTORICAL_ADVICE_OR_FORECAST_UNSUPPORTED"),
        ("What was the weather at this time?", "UNSUPPORTED_HISTORICAL_STATE_QUESTION"),
        ("What did the moon look like in the replay?", "UNSUPPORTED_HISTORICAL_STATE_QUESTION"),
    ],
)
def test_ba60_a6_unsupported_and_statistical_questions_fail_closed(
    normal_structure, normal_context, query, expected_code
):
    result = ask(query, normal_structure, normal_context)
    assert result is not None
    assert result.outcome == "REFUSAL"
    assert result.payload["outcome"] == "REFUSAL"
    assert result.code == expected_code
    assert result.payload["code"] == expected_code
    assert result.payload["claims"] == []
    assert result.payload["numbers"] == []
    assert result.payload["citations"] == []
    assert result.payload["historical_state"]["state_kind"] == "OBSERVED_HISTORICAL_STATE"
    assert result.payload["historical_state"]["statistics_policy"] == "UNRATIFIED_STATISTICS_NOT_PROMOTED"
    if expected_code == "CANONICAL_GAP_LONDON_MLR":
        assert "never substituted" in result.payload["detail"]
    if expected_code == "UNRATIFIED_HISTORICAL_STATISTIC":
        assert "no statistic is produced" in result.payload["detail"]


def test_ba60_a7_model_identifier_reconciliation_and_mismatch(
    normal_structure, normal_context
):
    for model in ("MOD.XAU.GAME.L1_L2_L3.V1", "XAU.GAME.L1_L2_L3.V1", "MOD.XAU.GAME"):
        text = f"What was Gold's Asian range at this time per {model}?"
        result = ask(text, normal_structure, normal_context)
        assert result is not None and result.outcome == "ANSWER", model
        assert result.payload["historical_state"]["capability"] == "asian_range"
        assert result.payload["historical_state"]["model_ids"] == list(GOLD_MODEL_IDS)
        entities = resolve_entities(text)
        assert model_ids(entities) == ("MOD.XAU.GAME.L1_L2_L3.V1",)
        assert unknown_model_ids(text) == ()

    mismatch = ask(
        "What was Gold's Asian range at this time for MOD.XAU.OTHER.V9?",
        normal_structure,
        normal_context,
    )
    assert mismatch is not None and mismatch.outcome == "REFUSAL"
    assert mismatch.code == "HISTORICAL_MODEL_MISMATCH"


def test_ba60_a8_context_validation_and_unavailable_provider(normal_structure, normal_context):
    query = "What was Gold's Asian range at this time?"
    no_context = resolve_historical_state(query, None, lambda **kw: normal_structure)
    assert no_context is not None and no_context.code == "HISTORICAL_CONTEXT_REQUIRED"

    non_gold = resolve_historical_state(
        query,
        {"instrument_id": "BTCUSD", "provider": "dukascopy", "as_of": "2026-02-10T21:00:00Z"},
        lambda **kw: normal_structure,
    )
    assert non_gold is not None and non_gold.code == "HISTORICAL_STATE_INSTRUMENT_UNSUPPORTED"

    naive = resolve_historical_state(
        query,
        {"instrument_id": "XAUUSD", "provider": "dukascopy", "as_of": "2026-02-10T21:00:00"},
        lambda **kw: normal_structure,
    )
    assert naive is not None and naive.code == "HISTORICAL_CONTEXT_INVALID"

    bad_iso = resolve_historical_state(
        query,
        {"instrument_id": "XAUUSD", "provider": "dukascopy", "as_of": "not-a-time"},
        lambda **kw: normal_structure,
    )
    assert bad_iso is not None and bad_iso.code == "HISTORICAL_CONTEXT_INVALID"

    no_provider = resolve_historical_state(query, normal_context, None)
    assert no_provider is not None and no_provider.code == "HISTORICAL_STATE_UNAVAILABLE"

    def raises(**kwargs):
        raise RuntimeError("boom")

    failed = resolve_historical_state(query, normal_context, raises)
    assert failed is not None and failed.code == "HISTORICAL_STATE_UNAVAILABLE"

    none = resolve_historical_state(query, normal_context, lambda **kw: None)
    assert none is not None and none.code == "HISTORICAL_STATE_UNAVAILABLE"

    selection_structure = {
        "status": "UNAVAILABLE",
        "reason": "PROVIDER_SELECTION_REQUIRED",
        "reason_text": "Multiple providers exist; select one.",
        "available_providers": ["dukascopy", "mt5_xauusd_pro"],
    }
    selection = ask(query, selection_structure, normal_context)
    assert selection.outcome == "REFUSAL"
    assert selection.code == "PROVIDER_SELECTION_REQUIRED"
    assert "available_providers: dukascopy, mt5_xauusd_pro" in selection.payload["findings"]

    missing_provider = ask(
        query,
        {
            "status": "UNAVAILABLE",
            "reason": "PROVIDER_NOT_AVAILABLE",
            "reason_text": "Requested provider has no recorded observations.",
            "available_providers": ["dukascopy"],
        },
        normal_context,
    )
    assert missing_provider.outcome == "REFUSAL"
    assert missing_provider.code == "PROVIDER_NOT_AVAILABLE"

    # Malformed non-dict resolution fails closed.
    bad_result = resolve_historical_state(query, normal_context, lambda **kw: "not-a-dict")
    assert bad_result is not None and bad_result.code == "HISTORICAL_STATE_UNAVAILABLE"


# ---------------------------------------------------------------------------
# BA-59 research questions remain on the unchanged corpus chain; HTTP wiring
# ---------------------------------------------------------------------------


def test_ba60_a9_ba59_research_questions_not_intercepted():
    ba59_questions = (
        "Explain the Gold Game architecture.",
        "Explain M1 Seed Break and Seed Reload.",
        "Explain the 68-to-80 acceptance state.",
        "Explain the Tuesday path model.",
        "Explain quarter-zone entry conditions.",
        "Explain why 132-to-168 was parked.",
        "What is the gold game setup on XAUUSD?",
    )
    for question in ba59_questions:
        assert detect_historical_capability(question) is None
        assert detect_unsupported_historical_question(question) is None
        assert resolve_historical_state(question, None, None) is None


def test_ba60_a10_http_historical_context_and_corpus_chain(normal_structure):
    corpus = build_corpus(CorpusMode.SYNTHETIC_DEMO)
    seen: list[dict] = []

    def provider_fn(**kwargs):
        seen.append(dict(kwargs))
        return normal_structure

    bundle = build_bundle(
        corpus=corpus,
        provision_dev_operator=True,
        historical_state_provider=provider_fn,
    )
    app = FastAPI()
    app.include_router(create_ask_router(bundle=bundle))
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {bundle.dev_token}"}

    response = client.post(
        "/forge/v1/ask",
        json={
            "query": "What was Gold's Asian range at this time?",
            "instrument_id": "XAUUSD",
            "provider": "dukascopy",
            "as_of": normal_structure["cutoff"],
        },
        headers=headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["contract"] == ASK_CONTRACT
    assert body["outcome"] == "ANSWER"
    data = body["data"]
    assert data["route_id"] == "historical-gold-state-offline"
    assert data["as_of"] == "2026-02-10T21:00:00Z"
    assert data["historical_state"]["provider"] == "dukascopy"
    assert data["historical_state"]["capability"] == "asian_range"
    assert "4300.00" in data["claims"][0]["text"]
    assert "4310.00" in data["claims"][0]["text"]
    assert seen[-1] == {
        "instrument_id": "XAUUSD",
        "as_of": datetime(2026, 2, 10, 21, 0, tzinfo=UTC_TZ),
        "provider": "dukascopy",
    }

    # Historical question without selected context fails closed.
    no_context = client.post(
        "/forge/v1/ask",
        json={"query": "What was Gold's Asian range at this time?"},
        headers=headers,
    )
    assert no_context.status_code == 200
    assert no_context.json()["outcome"] == "REFUSAL"
    assert no_context.json()["data"]["code"] == "HISTORICAL_CONTEXT_REQUIRED"

    # BA-59 research question still goes through the corpus chain and is not
    # answered by the historical provider.
    before = len(seen)
    research = client.post(
        "/forge/v1/ask",
        json={
            "query": "Explain the Gold Game architecture.",
            "instrument_id": "XAUUSD",
            "provider": "dukascopy",
            "as_of": normal_structure["cutoff"],
        },
        headers=headers,
    )
    assert research.status_code == 200
    research_body = research.json()
    assert len(seen) == before
    data = research_body.get("data") or {}
    assert data.get("route_id") != "historical-gold-state-offline"
    assert "historical_state" not in data
