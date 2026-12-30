"""BA-60.1 Gold sequence integrity and real M5 activation tests."""

from __future__ import annotations

import importlib.util
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from app.forge.ask_cerebus.historical_state import (
    answer_historical_state,
    parse_historical_context,
)
from app.forge.service.gold_calendar import (
    H1_DELTA,
    NY,
    UTC,
    expected_asian_session_m5_slots,
    expected_asian_session_slots,
    expected_h1_slots,
    expected_h1_slots_for_local_date,
)
from app.forge.service.gold_history import (
    MT5_SOURCE_SYMBOL,
    RECONCILIATION_POLICY,
    aggregate_m5,
    parse_broker_clock,
    reconcile_mt5_reports,
    validate_mt5_csv_file,
)
from app.forge.service.gold_structure import compute_gold_structure
from tests._ba60_fixtures import make_series

ROOT = Path(__file__).resolve().parents[1]


def _load_reproducer():
    path = ROOT / "scripts" / "ba601_reproduce_defects.py"
    spec = importlib.util.spec_from_file_location("ba601_reproduce_defects", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _ny(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=NY).astimezone(UTC)


def test_ba601_reproducer_defect_a_h1_never_claims_m5_confirmation():
    reproducer = _load_reproducer()
    result = reproducer.reproduce_defect_a()
    assert result["defect_a_present"] is False
    assert result["l1_status"] == "LOCKED"
    assert result["l1_setup"] == "STANDARD REKEY — SHORT"
    assert result["l1_action"] == "M5 RE-ENTRY"
    assert result["l1_m5_required_for_action"] is True
    assert result["rekey_state"] == "DEVELOPING"
    assert result["rekey_structural_state"] == "STRUCTURAL_CONFIRMED"
    assert result["rekey_required_confirmation_timeframe"] == "M5"
    assert result["rekey_confirmation_status"] == "NOT_OBSERVED"
    assert result["rekey_entry_eligibility"] == "NOT_ELIGIBLE"


def test_ba601_reproducer_defect_b_break_close_cannot_satisfy_later_recovery():
    reproducer = _load_reproducer()
    result = reproducer.reproduce_defect_b()
    assert result["defect_b_present"] is False
    assert result["seed_high"] == "3640.00"
    assert result["seed_low"] == "3600.00"
    assert result["seed_rekey_25"] == "3630.00"
    assert result["seed_rekey_50"] == "3620.00"
    assert result["seed_break_triggered"] is True
    assert result["seed_reload_visited"] is True
    assert result["seed_reload_triggered"] is False
    assert result["l3_rekey_state"] == "DEVELOPING"
    assert result["l3_rekey_source_state"] == "L3.SEED_BREAK"


def _seed_series(*, direction: str = "BULL", revisit_close: str, next_close: str | None = None):
    break_slot, revisit_slot = expected_h1_slots_for_local_date(date(2026, 1, 6))[:2]
    next_slot = expected_h1_slots_for_local_date(date(2026, 1, 6))[2]
    cutoff = (next_slot if next_close is not None else revisit_slot) + H1_DELTA
    seed_start = _ny(2026, 1, 1, 18)

    if direction == "BULL":
        seed = ("3600.00", "3640.00", "3610.00", "3620.00")
        break_bar = ("3635.00", "3650.00", "3640.00", "3648.00")
    else:
        seed = ("3600.00", "3640.00", "3620.00", "3610.00")
        break_bar = ("3590.00", "3605.00", "3600.00", "3592.00")

    def slot_fn(slot):
        if seed_start <= slot < break_slot:
            return seed
        if slot == break_slot:
            return break_bar
        if slot == revisit_slot:
            if direction == "BULL":
                return ("3622.00", "3635.00", "3640.00", revisit_close)
            return ("3600.00", "3618.00", "3605.00", revisit_close)
        if slot == next_slot and next_close is not None:
            if direction == "BULL":
                return ("3625.00", "3640.00", "3626.00", next_close)
            return ("3595.00", "3610.00", "3600.00", next_close)
        return ("4300.00", "4310.00", "4305.00", "4305.00")

    records = make_series(datetime(2025, 10, 1, tzinfo=UTC), cutoff, slot_fn=slot_fn)
    return records, cutoff


def test_ba601_seed_chronology_bullish_and_bearish_recovery_and_events():
    bull_records, bull_cutoff = _seed_series(direction="BULL", revisit_close="3622.00", next_close="3635.00")
    bull = compute_gold_structure(
        bull_records, cutoff=bull_cutoff, provider="dukascopy", available_providers=("dukascopy",)
    )
    seed = bull["layers"]["L3"]["seed"]
    assert seed["break_triggered"] is True
    assert seed["reload_visited"] is True
    assert seed["reload_triggered"] is True
    assert [e["event"] for e in seed["events"]] == [
        "SEED_ESTABLISHED",
        "DIRECTIONAL_BREAK",
        "RELOAD_REVISIT",
        "RELOAD_RECOVERY",
        "RELOAD_COMPLETED",
    ]
    for event in seed["events"]:
        assert event["timestamp"]
        assert event["candle_open"] and event["candle_close"]
        assert event["evidence"]
    assert seed["break_event"]["candle_close"] == seed["break_event"]["timestamp"]
    assert seed["revisit_event"]["candle_close"] == seed["revisit_event"]["timestamp"]
    assert seed["recovery_event"]["candle_close"] == seed["recovery_event"]["timestamp"]
    assert seed["recovery_event"]["timestamp"] > seed["revisit_event"]["timestamp"] > seed["break_event"]["timestamp"]
    assert seed["recovery_event"]["evidence"]["close"] == "3635.00"

    bear_records, bear_cutoff = _seed_series(direction="BEAR", revisit_close="3615.00", next_close="3605.00")
    bear = compute_gold_structure(
        bear_records, cutoff=bear_cutoff, provider="dukascopy", available_providers=("dukascopy",)
    )
    bear_seed = bear["layers"]["L3"]["seed"]
    assert bear_seed["direction"] == "BEAR"
    assert bear_seed["rekey_25"] == "3610.00"
    assert bear_seed["rekey_50"] == "3620.00"
    assert bear_seed["break_triggered"] is True
    assert bear_seed["reload_visited"] is True
    assert bear_seed["reload_triggered"] is True
    assert bear_seed["recovery_event"]["evidence"]["close"] == "3605.00"
    assert bear_seed["recovery_event"]["evidence"]["direction"] == "BEAR"


def test_ba601_seed_same_bar_revisit_recovery_ambiguity_is_explicit():
    break_slot, revisit_slot = expected_h1_slots_for_local_date(date(2026, 1, 6))[:2]
    cutoff = revisit_slot + H1_DELTA
    seed_start = _ny(2026, 1, 1, 18)

    def slot_fn(slot):
        if seed_start <= slot < break_slot:
            return ("3600.00", "3640.00", "3610.00", "3620.00")
        if slot == break_slot:
            return ("3635.00", "3650.00", "3640.00", "3648.00")
        if slot == revisit_slot:
            # Same candle touches the 25-50 zone and closes beyond 25%.
            return ("3622.00", "3636.00", "3622.00", "3634.00")
        return ("4300.00", "4310.00", "4305.00", "4305.00")

    records = make_series(datetime(2025, 10, 1, tzinfo=UTC), cutoff, slot_fn=slot_fn)
    structure = compute_gold_structure(
        records, cutoff=cutoff, provider="dukascopy", available_providers=("dukascopy",)
    )
    seed = structure["layers"]["L3"]["seed"]
    assert seed["reload_visited"] is True
    assert seed["reload_triggered"] is True
    assert seed["revisit_event"]["timestamp"] == seed["recovery_event"]["timestamp"]
    assert seed["recovery_event"]["evidence"]["same_bar_as_revisit"] is True


def test_ba601_seed_incomplete_and_future_mutation():
    break_slot, revisit_slot = expected_h1_slots_for_local_date(date(2026, 1, 6))[:2]
    cutoff = revisit_slot + H1_DELTA
    seed_start = _ny(2026, 1, 1, 18)

    def slot_fn(slot):
        if seed_start <= slot < break_slot:
            return ("3600.00", "3640.00", "3610.00", "3620.00")
        if slot == break_slot:
            return ("3635.00", "3650.00", "3640.00", "3648.00")
        if slot == revisit_slot:
            return ("3622.00", "3635.00", "3640.00", "3622.00")
        return ("4300.00", "4310.00", "4305.00", "4305.00")

    records = make_series(datetime(2025, 10, 1, tzinfo=UTC), cutoff, slot_fn=slot_fn)
    missing = next(iter(expected_h1_slots_for_local_date(date(2026, 1, 2))))
    incomplete_records = [r for r in records if r.open_time != missing]
    incomplete = compute_gold_structure(
        incomplete_records, cutoff=cutoff, provider="dukascopy", available_providers=("dukascopy",)
    )
    seed = incomplete["layers"]["L3"]["seed"]
    assert seed["break_triggered"] is False
    assert seed["reload_triggered"] is False
    assert seed["events"] == []
    assert incomplete["layers"]["L3"]["status"] == "INCOMPLETE"

    baseline = compute_gold_structure(
        records, cutoff=cutoff, provider="dukascopy", available_providers=("dukascopy",)
    )
    # Future data after the cutoff cannot change the result.
    mutated_records = list(records)
    future_slot = revisit_slot + H1_DELTA
    mutated_records.append(
        type(records[0])(
            provider_id="dukascopy",
            timeframe="H1",
            open_time=future_slot,
            close_time=future_slot + H1_DELTA,
            open_price="100.00",
            high_price="5000.00",
            low_price="90.00",
            close_price="4000.00",
        )
    )
    mutated = compute_gold_structure(
        mutated_records, cutoff=cutoff, provider="dukascopy", available_providers=("dukascopy",)
    )
    assert mutated["layers"]["L3"]["seed"]["events"] == baseline["layers"]["L3"]["seed"]["events"]
    assert mutated["layers"]["L3"]["rekey"] == baseline["layers"]["L3"]["rekey"]


def test_ba601_seed_reload_invalidation_and_break_invalidation():
    slots = expected_h1_slots_for_local_date(date(2026, 1, 6))
    break_slot, revisit_slot, invalid_slot = slots[:3]
    seed_start = _ny(2026, 1, 1, 18)

    def slot_fn(slot):
        if seed_start <= slot < break_slot:
            return ("3600.00", "3640.00", "3610.00", "3620.00")
        if slot == break_slot:
            return ("3635.00", "3650.00", "3640.00", "3648.00")
        if slot == revisit_slot:
            return ("3622.00", "3635.00", "3640.00", "3622.00")
        if slot == invalid_slot:
            return ("3590.00", "3625.00", "3624.00", "3600.00")
        return ("4300.00", "4310.00", "4305.00", "4305.00")

    cutoff = invalid_slot + H1_DELTA
    records = make_series(datetime(2025, 10, 1, tzinfo=UTC), cutoff, slot_fn=slot_fn)
    structure = compute_gold_structure(
        records, cutoff=cutoff, provider="dukascopy", available_providers=("dukascopy",)
    )
    seed = structure["layers"]["L3"]["seed"]
    assert seed["reload_visited"] is True
    assert seed["reload_invalidated"] is True
    assert seed["reload_triggered"] is False
    assert seed["reload_invalidation_event"]["event"] == "RELOAD_INVALIDATED"
    assert seed["reload_invalidation_event"]["evidence"]["invalidation_68"] == "3612.80"

    # Break invalidation before any revisit.
    inv_slot = slots[1]
    cutoff2 = inv_slot + H1_DELTA

    def slot_fn2(slot):
        if seed_start <= slot < break_slot:
            return ("3600.00", "3640.00", "3610.00", "3620.00")
        if slot == break_slot:
            return ("3635.00", "3650.00", "3640.00", "3648.00")
        if slot == inv_slot:
            # Closes below 50% (3620) without touching the 25-50 reload zone.
            return ("3595.00", "3615.00", "3615.00", "3605.00")
        return ("4300.00", "4310.00", "4305.00", "4305.00")

    records2 = make_series(datetime(2025, 10, 1, tzinfo=UTC), cutoff2, slot_fn=slot_fn2)
    structure2 = compute_gold_structure(
        records2, cutoff=cutoff2, provider="dukascopy", available_providers=("dukascopy",)
    )
    seed2 = structure2["layers"]["L3"]["seed"]
    assert seed2["break_invalidated"] is True
    assert seed2["break_invalidation_event"]["event"] == "BREAK_INVALIDATED"
    assert seed2["reload_visited"] is False
    assert seed2["reload_triggered"] is False


# ---------------------------------------------------------------------------
# Real M5 L1 activation
# ---------------------------------------------------------------------------


def _m5_record(slot: datetime, low: str, high: str, open_: str, close: str):
    class M5Rec:
        provider_id = "dukascopy"
        timeframe = "M5"
        open_time = slot
        close_time = slot + timedelta(minutes=5)
        open_price = open_
        high_price = high
        low_price = low
        close_price = close

    return M5Rec()


def _m5_l1_fixture():
    target_date = date(2026, 1, 9)
    pattern_slot = _ny(2026, 1, 9, 10)
    cutoff = pattern_slot + H1_DELTA
    target_slots = set(expected_asian_session_slots(target_date))
    m5_records = []
    session_dates = set()
    cursor = target_date
    while len(session_dates) < 21:
        if cursor.weekday() < 5:
            slots = expected_asian_session_m5_slots(cursor)
            if slots:
                session_dates.add(cursor)
                for slot in slots:
                    if cursor == target_date:
                        if slot == max(slots):
                            m5_records.append(_m5_record(slot, "111.00", "115.00", "112.00", "114.00"))
                        else:
                            m5_records.append(_m5_record(slot, "100.00", "140.00", "120.00", "120.00"))
                    else:
                        m5_records.append(_m5_record(slot, "4300.00", "4310.00", "4305.00", "4305.00"))
        cursor -= timedelta(days=1)

    def slot_fn(slot):
        if slot in target_slots:
            return ("100.00", "140.00", "120.00", "120.00")
        if slot == pattern_slot:
            return ("130.00", "156.00", "150.00", "148.00")
        return ("4300.00", "4310.00", "4305.00", "4305.00")

    h1_records = make_series(datetime(2025, 10, 1, tzinfo=UTC), cutoff, slot_fn=slot_fn)
    return h1_records, m5_records, cutoff, target_date


def test_ba601_l1_m5_asian_range_final_candle_and_concepts():
    h1_records, m5_records, cutoff, target_date = _m5_l1_fixture()
    structure = compute_gold_structure(
        h1_records,
        cutoff=cutoff,
        provider="dukascopy",
        available_providers=("dukascopy",),
        m5_records=m5_records,
    )
    l1 = structure["layers"]["L1"]
    assert l1["status"] == "LOCKED"
    assert l1["source_timeframe"] == "M5"
    assert l1["asian_range"]["high"] == "140.00"
    assert l1["asian_range"]["low"] == "100.00"
    final = l1["final_m5_candle"]
    expected_final_open = max(expected_asian_session_m5_slots(target_date))
    assert final["open_time"] == expected_final_open.isoformat().replace("+00:00", "Z")
    assert final["open_time_ny"].endswith("02:55:00-05:00")
    assert final["high"] == "115.00"
    assert l1["m5_refinement"]["final_candle_expected_open_ny"] == "02:55"
    assert l1["m5_refinement"]["final_candle_present"] is True
    assert l1["m5_refinement"]["session_expected_slots"] == 96
    assert l1["m5_refinement"]["session_present_slots"] == 96
    assert structure["m5_evidence"]["available"] is True
    assert structure["m5_evidence"]["final_asian_candle"]["open_time"] == final["open_time"]
    assert "no M1" in structure["m5_evidence"]["note"]
    concepts = l1["concepts"]
    assert concepts["structural_rekey_status"] == "STRUCTURAL_CONFIRMED"
    assert concepts["required_confirmation_timeframe"] == "M5"
    assert concepts["observed_confirmation_evidence"]["status"] == "NOT_OBSERVED"
    assert concepts["entry_eligibility"] == "NOT_ELIGIBLE"
    assert concepts["invalidation"]["price"] is not None
    rekey = structure["layers"]["L3"]["rekey"]
    assert rekey["state"] == "DEVELOPING"
    assert rekey["confirmation_status"] == "NOT_OBSERVED"
    assert rekey["entry_eligibility"] == "NOT_ELIGIBLE"
    assert structure["quarter_zone"]["status"] == "UNAVAILABLE"


def test_ba601_l1_m5_missing_slot_propagates_incomplete_data():
    h1_records, m5_records, cutoff, target_date = _m5_l1_fixture()
    dropped = min(expected_asian_session_m5_slots(target_date))
    truncated = [record for record in m5_records if record.open_time != dropped]
    structure = compute_gold_structure(
        h1_records,
        cutoff=cutoff,
        provider="dukascopy",
        available_providers=("dukascopy",),
        m5_records=truncated,
    )
    l1 = structure["layers"]["L1"]
    assert l1["status"] == "INCOMPLETE"
    assert l1["reason"] == "ASIAN_SESSION_M5_INCOMPLETE"
    assert l1["completeness"]["missing_slots"] == 1
    missing = structure["data_quality"]["missing_required_windows"]
    assert any(
        window.get("layer") == "L1" and window.get("source_timeframe") == "M5" for window in missing
    )


# ---------------------------------------------------------------------------
# History clock, provenance, reconciliation and quarantine
# ---------------------------------------------------------------------------


def _broker_csv(slots: list[datetime], rows: list[tuple[str, str, str, str, str]]) -> str:
    lines = ["Date,Time,Open,High,Low,Close,TickVol,Vol,Spread,Symbol"]
    for slot, (open_, high, low, close, tick) in zip(slots, rows):
        broker = (slot.astimezone(NY) + timedelta(hours=7)).replace(tzinfo=None)
        lines.append(
            f"{broker:%Y.%m.%d},{broker:%H:%M:%S},{open_},{high},{low},{close},{tick},0,0,{MT5_SOURCE_SYMBOL}"
        )
    return "\n".join(lines) + "\n"


def test_ba601_clock_ny_plus_seven_dst_and_provenance():
    inferred = parse_broker_clock("America/New_York+07:00")
    assert inferred.identifier == "America/New_York+07:00"
    assert inferred.alignment_provenance == "INFERRED_ALIGNMENT"
    assert inferred.broker_confirmed is False
    winter = inferred.to_utc(datetime(2026, 1, 5, 17, 0))
    summer = inferred.to_utc(datetime(2026, 7, 6, 17, 0))
    assert winter == datetime(2026, 1, 5, 15, 0, tzinfo=UTC)
    assert summer == datetime(2026, 7, 6, 14, 0, tzinfo=UTC)
    confirmed = parse_broker_clock("America/New_York+07:00", provenance="BROKER_CONFIRMED")
    assert confirmed.alignment_provenance == "BROKER_CONFIRMED"
    assert confirmed.broker_confirmed is True
    declared = inferred.with_provenance("DECLARED_CONVENTION")
    assert declared.broker_confirmed is False


def test_ba601_reconciliation_quarantine_preserves_conflicts_and_propagates_gaps(tmp_path):
    # Span the canonical Monday 17:00-18:00 NY closure so the clock convention
    # is verifiable; t0/t1 only A; t2 identical; t3 OHLC conflict; t4 non-price.
    slots = [
        _ny(2026, 1, 5, 16, 50),
        _ny(2026, 1, 5, 16, 55),
        _ny(2026, 1, 5, 18, 0),
        _ny(2026, 1, 5, 18, 5),
        _ny(2026, 1, 5, 18, 10),
    ]
    rows_a = [
        ("100.00", "101.00", "99.00", "100.50", "10"),
        ("101.00", "102.00", "100.00", "101.50", "11"),
        ("102.00", "103.00", "101.00", "102.50", "12"),
        ("103.00", "104.00", "102.00", "103.50", "13"),
        ("104.00", "105.00", "103.00", "104.50", "14"),
    ]
    rows_b = [
        ("101.00", "102.00", "100.00", "101.50", "11"),  # identical t1
        ("102.00", "103.00", "101.00", "102.50", "12"),  # identical t2
        ("103.00", "109.00", "102.00", "103.50", "13"),  # OHLC conflict t3
        ("104.00", "105.00", "103.00", "104.50", "99"),  # non-price conflict t4
    ]
    path_a = tmp_path / "a.csv"
    path_b = tmp_path / "b.csv"
    path_a.write_text(_broker_csv(slots, rows_a), encoding="utf-8")
    path_b.write_text(_broker_csv(slots[1:], rows_b), encoding="utf-8")
    clock = parse_broker_clock("America/New_York+07:00")
    report_a = validate_mt5_csv_file(
        str(path_a), broker_clock=clock, source_identity="archive-a", source_symbol=MT5_SOURCE_SYMBOL, instrument_id="XAUUSD"
    )
    report_b = validate_mt5_csv_file(
        str(path_b), broker_clock=clock, source_identity="archive-b", source_symbol=MT5_SOURCE_SYMBOL, instrument_id="XAUUSD"
    )
    assert report_a.total_rows == 5 and report_b.total_rows == 4
    result = reconcile_mt5_reports([report_a, report_b])
    summary = result.summary
    assert summary["policy"] == RECONCILIATION_POLICY
    assert summary["rows"]["overlapping_timestamps"] == 4
    assert summary["rows"]["exact_identical_overlaps_deduplicated"] == 2
    assert summary["rows"]["ohlc_conflicts"] == 1
    assert summary["rows"]["non_price_conflicts"] == 1
    assert summary["rows"]["quarantined_conflicts"] == 2
    assert summary["rows"]["canonical_bars"] == 3
    assert len(result.conflict_ledger) == 2
    by_time = {item["open_time_utc"]: item for item in result.conflict_ledger}
    assert by_time[slots[3].isoformat().replace("+00:00", "Z")]["classification"] == "OHLC_CONFLICT"
    assert by_time[slots[4].isoformat().replace("+00:00", "Z")]["classification"] == "NON_PRICE_CONFLICT"
    for entry in result.conflict_ledger:
        assert entry["quarantined"] is True
        assert len(entry["observations"]) == 2
        assert {obs["source_identity"] for obs in entry["observations"]} == {"archive-a", "archive-b"}
    assert {bar.open_time for bar in result.bars} == {slots[0], slots[1], slots[2]}
    assert summary["sources"][0]["broker_clock_provenance"] == "INFERRED_ALIGNMENT"
    assert summary["sources"][0]["broker_clock_confirmed"] is False
    # Quarantine gaps propagate: the 18:00 H1 bucket is incomplete and not emitted.
    hourly = aggregate_m5(result.bars, "H1")
    hour_start = _ny(2026, 1, 5, 18, 0)
    assert all(bar.open_time != hour_start for bar in hourly.bars)
    assert any(
        item.get("bucket_start") == hour_start.isoformat().replace("+00:00", "Z")
        for item in hourly.incomplete_buckets
    )


# ---------------------------------------------------------------------------
# Ask consistency and governed historical model snapshots
# ---------------------------------------------------------------------------


def test_ba601_historical_ask_communicates_six_concepts_and_seed_events():
    h1_records, m5_records, cutoff, _ = _m5_l1_fixture()
    structure = compute_gold_structure(
        h1_records,
        cutoff=cutoff,
        provider="dukascopy",
        available_providers=("dukascopy",),
        m5_records=m5_records,
    )
    context = parse_historical_context(
        {"instrument_id": "XAUUSD", "as_of": cutoff.isoformat().replace("+00:00", "Z"), "provider": "dukascopy"}
    )
    asian = answer_historical_state(structure, capability="asian_range", context_info=context)
    assert asian.outcome == "ANSWER"
    facts = asian.payload["facts"]
    assert facts["source_timeframe"] == "M5"
    assert facts["final_m5_candle"]["open_time_ny"].endswith("02:55:00-05:00")
    assert facts["concepts"]["required_confirmation_timeframe"] == "M5"
    asian_text = " ".join(c["text"] for c in asian.payload["claims"])
    assert "source M5" in asian_text and "02:55" in asian_text

    rekey = answer_historical_state(structure, capability="rekey", context_info=context)
    assert rekey.outcome == "ANSWER"
    rfacts = rekey.payload["facts"]
    assert rfacts["state"] == "DEVELOPING"
    assert rfacts["structural_rekey_status"] == "STRUCTURAL_CONFIRMED"
    assert rfacts["required_confirmation_timeframe"] == "M5"
    assert rfacts["confirmation_status"] == "NOT_OBSERVED"
    assert rfacts["entry_eligibility"] == "NOT_ELIGIBLE"
    assert rfacts["invalidation"]["price"] is not None
    rtext = " ".join(c["text"] for c in rekey.payload["claims"])
    assert "DEVELOPING" in rtext
    assert "H1 structure is never treated as M5 confirmation" in rtext
    assert "entry eligibility NOT_ELIGIBLE" in rtext


def test_ba601_publish_historical_snapshots_uses_m5_and_preserves_retention(tmp_path):
    from app.forge.market_data.bars import Bar, Finality, ProvenanceKind
    from app.forge.market_data.quality import QualityFlag
    from app.forge.service.model_materialization import XauGameMaterializer
    from app.forge.service.replay_feed import synthetic_series
    from app.forge.service.snapshot_store import GovernedSnapshotStore

    never = compute_gold_structure  # keep import explicit for test readers
    assert never is not None
    start = datetime(2026, 6, 15, 4, 0, tzinfo=UTC)  # 00:00 NY (EDT)
    end = datetime(2026, 6, 16, 12, 5, tzinfo=UTC)  # 08:05 NY next day
    candles = synthetic_series("XAUUSD", "M5", start, end, limit=600, seed=11)
    bars = tuple(
        Bar(
            instrument_id="XAUUSD",
            timeframe="M5",
            open_time=c.open_time,
            close_time=c.close_time,
            open=Decimal(c.open),
            high=Decimal(c.high),
            low=Decimal(c.low),
            close=Decimal(c.close),
            volume=c.volume,
            provider="mt5_xauusd_pro",
            finality=Finality.FINAL,
            source_timestamp=c.source_timestamp,
            quality_flags=frozenset({QualityFlag.COMPLETE}),
            provenance=ProvenanceKind.SOURCE_SLICE,
            source_ref="mt5:test:m5",
        )
        for c in candles
    )
    materializer = XauGameMaterializer()
    cutoff_a = datetime(2026, 6, 15, 12, 5, tzinfo=UTC)
    cutoff_b = datetime(2026, 6, 16, 12, 5, tzinfo=UTC)
    first = materializer.materialize(instrument_id="XAUUSD", bars=bars, as_of=cutoff_a)
    second = materializer.materialize(instrument_id="XAUUSD", bars=bars, as_of=cutoff_b)
    assert first.source_provenance == "mt5_xauusd_pro"
    assert first.provenance_class == "FIXTURE_REPLAY"
    assert second.source_provenance == "mt5_xauusd_pro"
    store = GovernedSnapshotStore(max_history=2)
    store.publish(first)
    store.publish(second)
    before = store.resolve(
        instrument_id="XAUUSD", model_id=first.model_id, model_version=first.model_version,
        as_of="2026-06-15T00:00:00Z", historical=True,
    )
    assert before.snapshot is None
    assert before.code == "HISTORICAL_UNAVAILABLE"
    same_day = store.resolve(
        instrument_id="XAUUSD", model_id=first.model_id, model_version=first.model_version,
        as_of="2026-06-15T16:00:00Z", historical=True,
    )
    assert same_day.snapshot is not None
    assert same_day.snapshot.snapshot_id == first.snapshot_id
    next_day = store.resolve(
        instrument_id="XAUUSD", model_id=second.model_id, model_version=second.model_version,
        as_of="2026-06-16T16:00:00Z", historical=True,
    )
    assert next_day.snapshot is not None
    assert next_day.snapshot.snapshot_id == second.snapshot_id


def test_ba601_service_provider_switch_uses_same_provider_m5_and_fails_closed():
    import hashlib

    from app.forge.service.gold_structure import GoldStructureService
    from app.forge.service.observation_store import (
        InMemoryObservationStore,
        ObservationRecord,
        observation_identity,
    )

    h1_records, m5_records, cutoff, _ = _m5_l1_fixture()

    def obs(record, provider: str, timeframe: str):
        opened = record.open_time.astimezone(UTC).isoformat().replace("+00:00", "Z")
        closed = record.close_time.astimezone(UTC).isoformat().replace("+00:00", "Z")
        identity = observation_identity(
            instrument_id="XAUUSD", provider_id=provider, timeframe=timeframe,
            open_time=opened, revision=1,
        )
        digest = hashlib.sha256(
            f"{provider}|{timeframe}|{opened}|{record.close_price}".encode("utf-8")
        ).hexdigest()
        return ObservationRecord(
            observation_id=identity,
            instrument_id="XAUUSD",
            provider_id=provider,
            timeframe=timeframe,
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
            source_identity=f"test:{provider}",
            source_digest=digest,
        )

    store = InMemoryObservationStore()
    for record in h1_records:
        store.ingest(obs(record, "dukascopy", "H1"))
    for record in m5_records:
        store.ingest(obs(record, "dukascopy", "M5"))
    # Second provider has H1 only and a different price range.
    for record in make_series(
        datetime(2025, 10, 1, tzinfo=UTC),
        cutoff,
        default_low="5000.00",
        default_high="5010.00",
        provider="mt5_xauusd_pro",
    ):
        store.ingest(obs(record, "mt5_xauusd_pro", "H1"))

    service = GoldStructureService(store)
    unselected = service.compute(as_of=cutoff)
    assert unselected["status"] == "UNAVAILABLE"
    assert unselected["reason"] == "PROVIDER_SELECTION_REQUIRED"

    refined = service.compute(as_of=cutoff, provider="dukascopy")
    assert refined["status"] == "AVAILABLE"
    assert refined["provider"] == "dukascopy"
    assert refined["layers"]["L1"]["source_timeframe"] == "M5"
    assert refined["layers"]["L1"]["asian_range"]["high"] == "140.00"
    assert refined["m5_evidence"]["bars_completed_by_cutoff"] > 0
    assert refined["m5_evidence"]["provider"] == "dukascopy"

    h1_only = service.compute(as_of=cutoff, provider="mt5_xauusd_pro")
    assert h1_only["status"] == "AVAILABLE"
    assert h1_only["provider"] == "mt5_xauusd_pro"
    assert h1_only["layers"]["L1"]["source_timeframe"] == "H1"
    assert h1_only["layers"]["L1"]["asian_range"]["high"] == "5010.00"
    assert h1_only["m5_evidence"]["available"] is False
