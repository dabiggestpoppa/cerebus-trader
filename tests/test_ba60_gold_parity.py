"""BA-60 dedicated Gold calculation parity tests (L1/L2/L3).

Frozen source of truth:
  corpus/indicators/xau/CEREBUS_XAU_L1_L2_L3_FINAL_V1.pine
  corpus/models/xau/CEREBUS_XAU_FINAL_MODEL_FREEZE_V1.md
  corpus/canonical/models/XAU_GAME_L1_L2_L3_MODEL_CARD_V1.md

No thresholds or rules are invented here: expected values come from the
frozen Pine constants/formulas and the canonical Gold calendar.
"""

from __future__ import annotations

import copy
import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from tests._ba60_fixtures import cutoff, flat_record, make_series, structure_at
from app.forge.service.gold_calendar import (
    H1_DELTA,
    NY,
    UTC,
    asian_session_date_for_bar,
    expected_asian_session_slots,
    expected_h1_slots_for_local_date,
    expected_monday_range_slots,
    expected_h1_slots,
    expected_trading_days,
    in_asian_session,
    in_monday_range,
    monday_range_week_key,
)
from app.forge.service.gold_structure import (
    GOLD_CALCULATION_REQUIREMENTS,
    GOLD_SOURCES,
    L1_REL_LOOKBACK,
    L1_REL_NORMAL_MAX,
    L1_REL_UNDER_MAX,
    L1_T1_MAX,
    L1_T2_MAX,
    L1_T3_MAX,
    L2_NORMAL_LOOKBACK,
    L2_NORMAL_MAX,
    L2_T1_MAX,
    L2_T2_MAX,
    L2_UNDER_MAX,
    _level_ext,
    _level_pct,
    compute_gold_structure,
)

ROOT = Path(__file__).resolve().parents[1]
PINE = (ROOT / "corpus/indicators/xau/CEREBUS_XAU_L1_L2_L3_FINAL_V1.pine").read_text(
    encoding="utf-8"
)
MODEL_FREEZE = (
    ROOT / "corpus/models/xau/CEREBUS_XAU_FINAL_MODEL_FREEZE_V1.md"
).read_text(encoding="utf-8")


def ny(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=NY).astimezone(UTC)


@pytest.fixture(scope="module")
def complete_series():
    start = datetime(2025, 5, 1, tzinfo=UTC)
    end = datetime(2026, 3, 10, tzinfo=UTC)
    return make_series(start, end)


# ---------------------------------------------------------------------------
# Frozen constants / formula parity
# ---------------------------------------------------------------------------


def test_ba60_p1_frozen_pine_constants_match_service():
    assert "float L1_T1_MAX = input.float(32.0" in PINE
    assert "float L1_T2_MAX = input.float(58.0" in PINE
    assert 'float L1_T3_MAX = input.float(95.0' in PINE
    assert "int l1RelativeLookback = input.int(20" in PINE
    assert 'float L1_REL_UNDER_MAX = input.float(0.75' in PINE
    assert 'float L1_REL_NORMAL_MAX = input.float(1.25' in PINE
    assert 'float L2_T1_MAX = input.float(18.13' in PINE
    assert 'float L2_T2_MAX = input.float(51.70' in PINE
    assert "int l2NormalLookback = input.int(26" in PINE
    assert 'float L2_UNDER_MAX = input.float(0.411' in PINE
    assert 'float L2_NORMAL_MAX = input.float(0.765' in PINE
    assert (L1_T1_MAX, L1_T2_MAX, L1_T3_MAX) == (
        Decimal("32.0"),
        Decimal("58.0"),
        Decimal("95.0"),
    )
    assert L1_REL_LOOKBACK == 20
    assert (L1_REL_UNDER_MAX, L1_REL_NORMAL_MAX) == (Decimal("0.75"), Decimal("1.25"))
    assert (L2_T1_MAX, L2_T2_MAX) == (Decimal("18.13"), Decimal("51.70"))
    assert L2_NORMAL_LOOKBACK == 26
    assert (L2_UNDER_MAX, L2_NORMAL_MAX) == (Decimal("0.411"), Decimal("0.765"))


def test_ba60_p2_level_formulas_match_pine():
    # Pine f_m1_level: dirEdge - dir * m1Range * pct / 100
    edge = Decimal("4310.00")
    rng = Decimal("10.00")
    assert _level_pct(edge, rng, 1, "25") == Decimal("4307.5000")
    assert _level_pct(edge, rng, 1, "68") == Decimal("4303.2000")
    assert _level_pct(edge, rng, 1, "132") == Decimal("4296.8000")
    assert _level_pct(edge, rng, -1, "68") == Decimal("4316.8000")
    # Pine f_ext_level: dirEdge + dir * m1Range * pct
    assert _level_ext(edge, rng, 1, "0.25") == Decimal("4312.5000")
    assert _level_ext(edge, rng, 1, "0.85") == Decimal("4318.5000")
    assert _level_ext(edge, rng, -1, "0.50") == Decimal("4305.0000")
    assert "f_m1_level" in PINE and "f_ext_level" in PINE


def test_ba60_p3_parity_sources_and_m5_requirements_are_explicit():
    assert "CEREBUS_XAU_L1_L2_L3_FINAL_V1.pine" in " ".join(GOLD_SOURCES)
    assert "M5" in json.dumps(GOLD_CALCULATION_REQUIREMENTS)
    text = json.dumps(GOLD_CALCULATION_REQUIREMENTS)
    # H1-only base state is documented and L1 M5 re-entry is explicitly separate.
    assert "H1" in text
    assert "manufactured from M5 data" in text and "forbidden" in text


# ---------------------------------------------------------------------------
# L1 — Asian range, tiers, relative state, extras, unfinished/missing checks
# ---------------------------------------------------------------------------


def test_ba60_p4_l1_complete_session_locked_with_pine_formulas(complete_series):
    # Monday 2026-03-09 04:00 NY: Asian session (Sun 19 -> Mon 03) closed at 03:00.
    out = structure_at(complete_series, ny(2026, 3, 9, 4))
    assert out["status"] == "AVAILABLE"
    l1 = out["layers"]["L1"]
    assert l1["status"] == "LOCKED"
    assert l1["session_date"] == "2026-03-09"
    assert l1["asian_range"] == {
        "high": "4310.00",
        "low": "4300.00",
        "mid": "4305.00",
        "size": "10.00",
    }
    assert l1["tier"] == "L1-T1"  # 10 <= 32
    assert l1["relative_state"] == "NORMAL"  # 10 / median(10) = 1.0
    assert l1["relative_lookback_sessions"] == 20
    assert l1["relative_lookback_complete"] is True
    assert l1["extensions"] == {
        "up_32": "4313.20",
        "up_68": "4316.80",
        "down_32": "4296.80",
        "down_68": "4293.20",
    }
    assert l1["tier_thresholds"] == {"T1_max": "32.0", "T2_max": "58.0", "T3_max": "95.0"}
    labels = {lvl["level_id"]: lvl["price"] for lvl in out["levels"]}
    assert labels["L1.ASIAN_HIGH"] == "4310.00"
    assert labels["L1.ASIAN_LOW"] == "4300.00"
    assert labels["L1.ASIAN_MID"] == "4305.00"
    assert labels["L1.ASIAN_UP32"] == "4313.20"
    assert labels["L1.ASIAN_DN32"] == "4296.80"


def test_ba60_p5_l1_unfinished_asian_session_is_building_not_finalized(complete_series):
    # Monday 2026-02-09 00:00 NY: session started Sun 19:00; 5/8 slots completed.
    out = structure_at(complete_series, ny(2026, 2, 9, 0))
    l1 = out["layers"]["L1"]
    assert l1["status"] == "BUILDING"
    assert l1["reason"] == "ASIAN_SESSION_IN_PROGRESS"
    # The prior locked session remains the reported range; the in-progress
    # session appears only as an explicit provisional building_session.
    assert l1["session_date"] == "2026-02-06"
    assert l1["building_session"]["session_date"] == "2026-02-09"
    assert l1["building_session"]["provisional"] is True
    assert l1["building_session"]["observed_slots"] == 5
    assert l1["building_session"]["expected_slots"] == 8
    assert out["state"] == "BUILDING"


def test_ba60_p6_l1_session_finalizes_at_exact_session_end_cutoff(complete_series):
    # Monday 03:00 NY is the exact end of the Asian session (last slot 02:00-03:00).
    out = structure_at(complete_series, ny(2026, 2, 10, 3))
    l1 = out["layers"]["L1"]
    assert l1["status"] == "LOCKED"
    assert l1["session_date"] == "2026-02-10"
    assert l1["building_session"] is None
    assert l1["completeness"]["complete"] is True


def test_ba60_p7_l1_missing_bar_in_asian_session_is_incomplete():
    session_date = datetime(2026, 2, 10).date()
    missing_slot = expected_asian_session_slots(session_date)[3]
    records = make_series(
        datetime(2025, 5, 1, tzinfo=UTC),
        datetime(2026, 2, 15, tzinfo=UTC),
        drop={missing_slot},
    )
    out = structure_at(records, ny(2026, 2, 10, 4))
    l1 = out["layers"]["L1"]
    assert l1["status"] == "INCOMPLETE"
    assert l1["reason"] == "ASIAN_SESSION_MISSING_BARS"
    assert l1["completeness"]["complete"] is False
    assert l1["completeness"]["missing_slots"] == 1
    missing = out["data_quality"]["missing_required_windows"]
    assert any(w["layer"] == "L1" and "Asian session" in w["window"] for w in missing)
    assert out["state"] == "INCOMPLETE"


def test_ba60_p8_l1_incomplete_relative_lookback_blocks_full_lock():
    # Series begins only two sessions before the cutoff: the 20-session median
    # requires 20 complete sessions and must not be silently claimed as LOCKED.
    records = make_series(
        datetime(2026, 2, 4, tzinfo=UTC),
        datetime(2026, 2, 15, tzinfo=UTC),
    )
    out = structure_at(records, ny(2026, 2, 10, 4))
    l1 = out["layers"]["L1"]
    assert l1["status"] == "INCOMPLETE"
    assert l1["reason"] == "ASIAN_RELATIVE_LOOKBACK_INCOMPLETE"
    assert l1["relative_lookback_complete"] is False
    assert l1["relative_state"] == "INCOMPLETE"
    assert any(
        w["layer"] == "L1" and w["window"] == "20-session Asian relative lookback"
        for w in out["data_quality"]["missing_required_windows"]
    )


def test_ba60_p9_l1_tier_thresholds_and_setup_invalidation():
    # Target session 2026-01-09 (Friday) range 100-120 size=20 (L1-T1).
    # All earlier Asian sessions use default 4300-4310 so lookback is complete.
    target_session = datetime(2026, 1, 9).date()
    slots_target = set(expected_asian_session_slots(target_session))
    last_slot = ny(2026, 1, 9, 10)

    def slot_fn(slot):
        if slot in slots_target:
            return "100.00", "120.00", "110.00", "110.00"
        if slot == last_slot:
            # high >= arUp132=126.40 and close < 126.40 -> DEEP RESET - SHORT
            return "118.00", "127.00", "120.00", "125.00"
        return "4300.00", "4310.00", None, None

    records = make_series(
        datetime(2025, 10, 1, tzinfo=UTC),
        ny(2026, 1, 9, 12),
        slot_fn=slot_fn,
    )
    out = structure_at(records, ny(2026, 1, 9, 11))
    l1 = out["layers"]["L1"]
    assert l1["status"] == "LOCKED"
    assert l1["tier"] == "L1-T1"
    assert l1["asian_range"]["low"] == "100.00"
    assert l1["asian_range"]["high"] == "120.00"
    assert l1["asian_range"]["mid"] == "110.00"
    assert l1["asian_range"]["size"] == "20.00"
    assert l1["setup"] == "DEEP RESET — SHORT"
    assert l1["action"] == "M5 RE-ENTRY"
    assert l1["m5_required_for_action"] is True
    assert l1["target"] == "110.00"
    assert l1["invalidation"] == "133.60"  # arHi + ar*0.68 = 120 + 13.60
    # Relative state: current 20 vs median(4300-4310=10 for preceding sessions)
    # => exactly 2.0x -> OVER (> 1.25).
    assert l1["relative_state"] == "OVER"


def test_ba60_p10_dst_changes_asian_session_utc_slots_and_finalizes(complete_series):
    # US DST begins Sunday 2026-03-08 02:00 NY. Friday 2026-03-06 is EST
    # (session starts Thu 19:00 EST = Fri 00:00Z); Monday 2026-03-09 is EDT
    # (session starts Sun 19:00 EDT = Sun 23:00Z).
    before = expected_asian_session_slots(datetime(2026, 3, 6).date())
    after = expected_asian_session_slots(datetime(2026, 3, 9).date())
    assert len(before) == len(after) == 8
    assert before[0] == datetime(2026, 3, 6, 0, 0, tzinfo=UTC)
    assert after[0] == datetime(2026, 3, 8, 23, 0, tzinfo=UTC)
    out = structure_at(complete_series, ny(2026, 3, 9, 4))
    l1 = out["layers"]["L1"]
    assert l1["status"] == "LOCKED"
    assert l1["session_date"] == "2026-03-09"
    assert l1["completeness"]["expected_slots"] == 8
    assert l1["completeness"]["present_slots"] == 8


# ---------------------------------------------------------------------------
# L2 — Monday Range finality, tiers, weekly pace, Tuesday checkpoint
# ---------------------------------------------------------------------------


def test_ba60_p11_monday_range_building_then_locked_at_exact_finality(complete_series):
    # Week of Monday 2026-02-09. At 16:00 NY the final MR slot 16:00-17:00 is
    # not complete yet -> BUILDING. At 17:00 NY it is complete -> LOCKED.
    building = structure_at(complete_series, ny(2026, 2, 9, 16))
    mr_b = building["layers"]["L2"]["monday_range"]
    assert mr_b["status"] == "BUILDING"
    assert mr_b["locked"] is False
    assert building["layers"]["L2"]["tier"] is None

    locked = structure_at(complete_series, ny(2026, 2, 9, 17))
    mr_l = locked["layers"]["L2"]["monday_range"]
    assert mr_l["status"] == "LOCKED"
    assert mr_l["locked"] is True
    assert mr_l["high"] == "4310.00"
    assert mr_l["low"] == "4300.00"
    assert mr_l["size"] == "10.00"
    assert mr_l["mid"] == "4305.00"
    assert mr_l["observed_mr_slots"] == mr_l["expected_mr_slots"]
    assert locked["layers"]["L2"]["tier"] == "W-T1"  # 10 <= 18.13
    assert locked["layers"]["L2"]["status"] == "LOCKED"
    assert locked["layers"]["L2"]["reason"] is None


def test_ba60_p12_monday_range_canonical_window_and_london_range_gap(complete_series):
    week_key = datetime(2026, 2, 9).date()
    expected = expected_monday_range_slots(week_key)
    # Market opens Sunday 18:00 NY (not 17:00); Pine inMondayRange covers Sun>=17/Mon<17.
    assert expected[0] == datetime(2026, 2, 8, 18, 0, tzinfo=NY).astimezone(UTC)
    assert expected[-1] == datetime(2026, 2, 9, 16, 0, tzinfo=NY).astimezone(UTC)
    assert len(expected) == 23
    assert in_monday_range(datetime(2026, 2, 8, 18, 0, tzinfo=NY)) is True
    assert in_monday_range(datetime(2026, 2, 9, 16, 59, tzinfo=NY)) is True
    assert in_monday_range(datetime(2026, 2, 9, 17, 0, tzinfo=NY)) is False
    assert monday_range_week_key(datetime(2026, 2, 8, 18, 0, tzinfo=NY)) == week_key

    out = structure_at(complete_series, ny(2026, 2, 10, 16))
    london = out["monday_london_range"]
    assert london["status"] == "UNAVAILABLE"
    assert london["reason"] == "CANONICAL_GAP_LONDON_MLR"
    assert london["canonical_gap"] == "GAP-2"
    # L2 exposes the canonical gap without substituting Monday Range.
    assert out["layers"]["L2"]["monday_london_range"]["status"] == "UNAVAILABLE"
    assert out["layers"]["L2"]["monday_london_range"]["reason"] == "CANONICAL_GAP_LONDON_MLR"


def test_ba60_p13_monday_range_missing_bar_is_incomplete_no_tier():
    week_key = datetime(2026, 2, 9).date()
    missing_slot = expected_monday_range_slots(week_key)[10]
    records = make_series(
        datetime(2025, 5, 1, tzinfo=UTC),
        ny(2026, 2, 13, 17),
        drop={missing_slot},
    )
    out = structure_at(records, ny(2026, 2, 10, 12))
    l2 = out["layers"]["L2"]
    mr = l2["monday_range"]
    assert mr["status"] == "INCOMPLETE"
    assert mr["locked"] is False
    assert mr["completeness"]["missing_slots"] == 1
    assert l2["status"] == "INCOMPLETE"
    assert l2["reason"] == "MONDAY_RANGE_MISSING_BARS"
    assert l2["tier"] is None
    assert l2["weekly_occ"] is False
    assert any(
        w["layer"] == "L2" and "Monday Range week 2026-02-09" in w["window"]
        for w in out["data_quality"]["missing_required_windows"]
    )


def test_ba60_p14_tuesday_checkpoint_locks_at_first_bar_after_1500_ny():
    week_key = datetime(2026, 2, 9).date()

    def slot_fn(slot):
        wk = monday_range_week_key(slot)
        if wk == week_key:
            if in_monday_range(slot):
                return "4300.00", "4310.00", "4305.00", "4305.00"
            # Tuesday 15:00 NY bar: week high 4315, close 4314 -> week range
            # 15 vs normal median 20 => consumption 0.75 NORMAL (<= 0.765);
            # location (4314-4300)/(4315-4300)=0.9333 UPPER THIRD.
            if slot >= ny(2026, 2, 10, 15):
                return "4300.00", "4315.00", "4314.00", "4314.00"
            return "4300.00", "4312.00", "4305.00", "4305.00"
        # Prior weeks: complete weekly range 20 (4300-4320), normal median 20.
        return "4300.00", "4320.00", "4310.00", "4310.00"

    records = make_series(
        datetime(2025, 5, 1, tzinfo=UTC),
        datetime(2026, 2, 15, tzinfo=UTC),
        slot_fn=slot_fn,
    )
    # Before the 15:00 NY bar completes: BUILDING.
    before = structure_at(records, ny(2026, 2, 10, 15))
    l2_before = before["layers"]["L2"]
    assert l2_before["tuesday_path"]["status"] == "BUILDING"
    assert l2_before["tuesday_path"]["locked"] is False

    # At 16:00 NY the 15:00-16:00 bar is completed and the checkpoint locks.
    after = structure_at(records, ny(2026, 2, 10, 16))
    l2_after = after["layers"]["L2"]
    tp = l2_after["tuesday_path"]
    assert tp["status"] == "LOCKED"
    assert tp["locked"] is True
    assert tp["checkpoint"] == "Tuesday 15:00 NY"
    assert tp["pace_at_lock"] == "NORMAL"  # 20 / median(20) = 1.0
    assert tp["location_at_lock"] == "UPPER THIRD"
    assert tp["direction"] == "LONG PATH"
    assert l2_after["weekly_pace"] == "NORMAL"
    assert l2_after["weekly_consumption"] == "0.75"
    assert l2_after["normal_week_median"] == "20.00"
    assert l2_after["normal_week_lookback_complete"] is True
    assert l2_after["weekly_occ"] is True
    assert l2_after["weekly_direction"] == "LONG PATH"


def test_ba60_p15_l2_weekly_tier_thresholds_and_lookback_incomplete():
    # Week Monday 2026-02-09 observed 40,50,51.70 sizes -> W-T1/W-T2/W-T3.
    week_key = datetime(2026, 2, 9).date()
    for size, expected_tier in (("51.70", "W-T2"), ("51.71", "W-T3"), ("18.13", "W-T1")):
        def slot_fn(slot, size=size):
            if monday_range_week_key(slot) == week_key:
                return "4000.00", format(Decimal("4000.00") + Decimal(size), "f"), None, None
            return "4000.00", "4050.00", None, None

        records = make_series(
            datetime(2025, 5, 1, tzinfo=UTC),
            datetime(2026, 2, 15, tzinfo=UTC),
            slot_fn=slot_fn,
        )
        out = structure_at(records, ny(2026, 2, 10, 12))
        l2 = out["layers"]["L2"]
        assert l2["monday_range"]["status"] == "LOCKED"
        assert l2["tier"] == expected_tier

    # Incomplete weekly lookback: only ~5 prior weeks available -> INCOMPLETE,
    # weekly pace INCOMPLETE, no consumption ratio asserted.
    short = make_series(
        datetime(2025, 12, 15, tzinfo=UTC),
        datetime(2026, 2, 15, tzinfo=UTC),
    )
    out = structure_at(short, ny(2026, 2, 10, 12))
    l2 = out["layers"]["L2"]
    assert l2["status"] == "INCOMPLETE"
    assert l2["reason"] == "WEEKLY_LOOKBACK_INCOMPLETE"
    assert l2["normal_week_lookback_complete"] is False
    assert l2["weekly_pace"] == "INCOMPLETE"
    assert l2["weekly_consumption"] is None
    assert any(
        w["layer"] == "L2" and w["window"] == "26 completed weekly ranges"
        for w in out["data_quality"]["missing_required_windows"]
    )


def test_ba60_p16_stale_cutoff_has_no_weekly_tier(complete_series):
    # Last bar ends Friday 2026-02-13; cutoff Monday 2026-02-16 12:00 NY in a
    # new week with no observations -> STALE, never previous week's tier.
    records = [
        r
        for r in complete_series
        if r.open_time < ny(2026, 2, 14, 0)
    ]
    out = structure_at(records, ny(2026, 2, 16, 12))
    assert out["status"] == "AVAILABLE"
    assert out["state"] == "STALE"
    assert out["data_quality"]["stale"] is True
    l2 = out["layers"]["L2"]
    assert l2["status"] == "STALE"
    assert l2["tier"] is None
    assert l2["monday_range"]["status"] == "STALE"
    assert l2["weekly_occ"] is False


# ---------------------------------------------------------------------------
# L3 — seed, quarter prior, full M1, acceptance, rekeys, invalidations
# ---------------------------------------------------------------------------


def test_ba60_p17_l3_seed_prior_m1_levels_locked(complete_series):
    out = structure_at(complete_series, ny(2026, 2, 10, 16))
    l3 = out["layers"]["L3"]
    assert l3["status"] == "LOCKED"
    seed = l3["seed"]
    assert seed["status"] == "LOCKED"
    assert seed["direction"] == "BULL"
    assert seed["range"] == "10.00"
    assert seed["directional_edge"] == "4310.00"
    assert seed["rekey_25"] == "4307.50"
    assert seed["rekey_50"] == "4305.00"
    assert seed["rekey_68"] == "4303.20"
    assert seed["target_025"] == "4312.50"
    assert seed["target_050"] == "4315.00"
    assert l3["quarter_prior"]["status"] == "LOCKED"
    assert l3["quarter_prior"]["direction"] == "BULL"
    m1 = l3["m1"]
    assert m1["status"] == "LOCKED"
    assert m1["direction"] == "BULL"
    assert m1["range"] == "10.00"
    assert m1["high"] == "4310.00"
    assert m1["low"] == "4300.00"
    assert m1["levels"]["25"] == "4307.50"
    assert m1["levels"]["50"] == "4305.00"
    assert m1["levels"]["68"] == "4303.20"
    assert m1["levels"]["80"] == "4302.00"
    assert m1["levels"]["100"] == "4300.00"
    assert m1["levels"]["120"] == "4298.00"
    assert m1["levels"]["132"] == "4296.80"
    assert m1["levels"]["168"] == "4293.20"
    assert m1["levels"]["-25"] == "4312.50"
    assert m1["levels"]["-50"] == "4315.00"
    assert m1["levels"]["-85"] == "4318.50"
    labels = {lvl["level_id"]: lvl["price"] for lvl in out["levels"]}
    assert labels["L3.M1_68"] == "4303.20"
    assert labels["L3.SEED_25"] == "4307.50"


def test_ba60_p17b_lookbacks_do_not_skip_missing_whole_sessions_or_weeks(
    complete_series,
):
    # A missing whole Asian session inside the last 20 expected sessions must
    # not be replaced by an older session from before the gap.
    gap_date = datetime(2026, 1, 15).date()
    l1_records = [
        record
        for record in complete_series
        if asian_session_date_for_bar(record.open_time) != gap_date
    ]
    l1_out = structure_at(l1_records, ny(2026, 2, 10, 16))
    l1 = l1_out["layers"]["L1"]
    assert l1["status"] == "INCOMPLETE"
    assert l1["reason"] == "ASIAN_RELATIVE_LOOKBACK_INCOMPLETE"
    assert l1["relative_lookback_complete"] is False
    missing_l1 = [
        w
        for w in l1_out["data_quality"]["missing_required_windows"]
        if w["layer"] == "L1"
    ]
    assert missing_l1
    assert gap_date.isoformat() in missing_l1[0]["missing_session_samples"]

    # A missing whole week inside the required 26 prior weeks must not be
    # replaced by an older complete week from before the gap.
    gap_week = date(2025, 12, 8)
    l2_records = [
        record
        for record in complete_series
        if monday_range_week_key(record.open_time) != gap_week
    ]
    l2_out = structure_at(l2_records, ny(2026, 2, 10, 16))
    l2 = l2_out["layers"]["L2"]
    assert l2["status"] == "INCOMPLETE"
    assert l2["reason"] == "WEEKLY_LOOKBACK_INCOMPLETE"
    assert l2["normal_week_lookback_complete"] is False
    assert l2["normal_week_lookback_weeks"] == 25
    missing_l2 = [
        w
        for w in l2_out["data_quality"]["missing_required_windows"]
        if w["layer"] == "L2"
    ]
    assert missing_l2
    assert gap_week.isoformat() in missing_l2[0]["missing_week_samples"]
    assert l2["weekly_pace"] == "INCOMPLETE"
    assert l2["weekly_consumption"] is None


def test_ba60_p18_quarter_boundary_resets_state_and_seed_builds_then_locks(complete_series):
    # 2025-12-31 is Q4; first Q1 2026 trading day is Thu 2026-01-01 (evening open).
    q4 = structure_at(complete_series, ny(2025, 12, 31, 17, 30))
    assert q4["layers"]["L3"]["quarter"]["year"] == 2025
    assert q4["layers"]["L3"]["quarter"]["quarter"] == 4

    day2 = structure_at(complete_series, ny(2026, 1, 2, 16))
    l3_day2 = day2["layers"]["L3"]
    assert l3_day2["quarter"]["year"] == 2026
    assert l3_day2["quarter"]["quarter"] == 1
    assert l3_day2["quarter"]["trading_days_in_m1_seen"] == 2
    assert l3_day2["seed"]["status"] == "BUILDING"
    assert l3_day2["status"] == "BUILDING"

    # First bar of D4 (2026-01-06) locks the D1-D3 seed.
    day4_open = expected_h1_slots(ny(2026, 1, 6, 0), ny(2026, 1, 6, 2))[0]
    after_d4 = structure_at(complete_series, day4_open + H1_DELTA)
    l3_d4 = after_d4["layers"]["L3"]
    assert l3_d4["seed"]["status"] == "LOCKED"
    assert l3_d4["quarter"]["trading_days_in_m1_seen"] == 4
    # Quarter prior is not due until trading day 12.
    assert l3_d4["quarter_prior"]["status"] == "BUILDING"


def test_ba60_p19_seed_break_developing_then_reload_confirmed_rekey():
    # Seed days D1-D3 (Jan 1, Jan 2, Jan 5 2026): range 100-110, close 105.
    # D4 Jan 6 first bar closes 113 => next bar sees prev_close 113 > seed edge
    # 110 -> Seed Break triggered. Jan 7 revisit 104-108 (25-50 zone) then H1
    # recovery close above seed25=107.5 -> Seed Reload triggered/confirmed.
    start = datetime(2025, 10, 1, tzinfo=UTC)
    end = ny(2026, 1, 8, 0)

    def base_slot_fn(slot):
        d = slot.astimezone(NY).date()
        # Pine accumulates the seed while qTradeDay is 1..3; Sunday Jan 4
        # evening bars occur before the D3 weekday increment, so keep them in
        # the same controlled range for this fixture.
        if d in (
            datetime(2026, 1, 1).date(),
            datetime(2026, 1, 2).date(),
            datetime(2026, 1, 4).date(),
            datetime(2026, 1, 5).date(),
        ):
            return "100.00", "110.00", "105.00", "105.00"
        if d == datetime(2026, 1, 6).date():
            # Low stays above seed25 (107.50): break only, no reload visit.
            return "108.50", "114.00", "109.00", "113.00"
        return "4300.00", "4310.00", None, None

    break_records = make_series(
        start,
        ny(2026, 1, 6, 6),
        slot_fn=base_slot_fn,
    )
    # Day4 first bar at 00:00 NY closes at 01:00; second bar at 01:00 evaluates
    # prev_close=113 and triggers Seed Break. Cutoff after 02:00 NY bar.
    break_out = structure_at(break_records, ny(2026, 1, 6, 3))
    l3_break = break_out["layers"]["L3"]
    assert l3_break["seed"]["status"] == "LOCKED"
    assert l3_break["seed"]["break_triggered"] is True
    assert l3_break["seed"]["reload_triggered"] is False
    assert l3_break["rekey"]["state"] == "DEVELOPING"
    assert l3_break["rekey"]["source_state"] == "L3.SEED_BREAK"
    assert l3_break["setup"] == "M1 SEED BREAK"
    assert l3_break["target"] == "112.50"  # seedX25 = 110 + 1*10*0.25
    assert l3_break["invalidation"] == "105.00"  # seed50

    jan7_slots = expected_h1_slots(ny(2026, 1, 7, 0), ny(2026, 1, 8, 0))
    # Visit slot: low 104 <= seed25 107.5 and high 108 >= seed50 105.
    visit_slot = jan7_slots[2]
    # Next bar closes above seed25 (110); the bar after that evaluates prev_close.
    recover_slot = jan7_slots[3]
    confirm_slot = jan7_slots[4]

    def reload_slot_fn(slot):
        d = slot.astimezone(NY).date()
        if d == datetime(2026, 1, 7).date():
            if slot < visit_slot:
                # Stay above seed25 before the deliberate visit.
                return "108.50", "114.00", "109.00", "113.00"
            if slot == visit_slot:
                return "104.00", "108.00", "106.00", "106.00"
            if slot >= recover_slot:
                return "108.00", "112.00", "109.00", "110.00"
        return base_slot_fn(slot)

    reload_records = make_series(
        start,
        confirm_slot + H1_DELTA,
        slot_fn=reload_slot_fn,
    )
    reload_out = structure_at(reload_records, confirm_slot + H1_DELTA)
    l3_reload = reload_out["layers"]["L3"]
    assert l3_reload["seed"]["break_triggered"] is True
    assert l3_reload["seed"]["reload_visited"] is True
    assert l3_reload["seed"]["reload_triggered"] is True
    assert l3_reload["rekey"]["state"] == "CONFIRMED"
    assert l3_reload["rekey"]["source_state"] == "L3.SEED_RELOAD"
    assert l3_reload["setup"] == "M1 SEED RELOAD"
    assert l3_reload["entry"] == "RECOVERY THROUGH SEED 25"


def test_ba60_p20_seed_missing_bar_is_incomplete_not_rekey():
    seed_days = {
        datetime(2026, 1, 1).date(),
        datetime(2026, 1, 2).date(),
        datetime(2026, 1, 5).date(),
    }
    seed_slots = []
    for day in expected_trading_days(2026, 1)[:3]:
        seed_slots.extend(expected_h1_slots_for_local_date(day))
    missing = seed_slots[len(seed_slots) // 2]
    records = make_series(
        datetime(2025, 10, 1, tzinfo=UTC),
        ny(2026, 1, 8, 0),
        drop={missing},
    )
    out = structure_at(records, ny(2026, 1, 6, 3))
    l3 = out["layers"]["L3"]
    assert l3["seed"]["status"] == "INCOMPLETE"
    assert l3["seed"]["break_triggered"] is False
    assert l3["status"] == "INCOMPLETE"
    assert l3["reason"] == "REQUIRED_HISTORICAL_WINDOW_INCOMPLETE"
    assert any(
        w["layer"] == "L3" and w["window"] == "D1-D3 seed"
        for w in out["data_quality"]["missing_required_windows"]
    )


def test_ba60_p21_acceptance_ladder_states_and_gap_reset():
    # M2 starts Sunday 2026-02-01 18:00 NY. Control completed H1 closes in M2
    # to hit the frozen acceptance states without inventing thresholds.
    m2_start = ny(2026, 2, 1, 18)
    m2_slots = [
        slot
        for slot in expected_h1_slots(m2_start, ny(2026, 2, 10, 0))
        if slot.astimezone(NY).month == 2
    ]

    def series_with_m2_close(close_price: str, count: int, drop_slot=None):
        selected = set(m2_slots[:count])
        dropped = {drop_slot} if drop_slot is not None else set()

        def slot_fn(slot):
            if slot in selected:
                return "4290.00", "4310.00", close_price, close_price
            return "4300.00", "4310.00", None, None

        return make_series(
            datetime(2025, 5, 1, tzinfo=UTC),
            m2_slots[count - 1] + H1_DELTA,
            slot_fn=slot_fn,
            drop=dropped,
        )

    # Close 4303.00: beyond 68 (4303.20) but not beyond 80 (4302.00).
    rec68 = series_with_m2_close("4303.00", 12)
    out68 = structure_at(rec68, m2_slots[11] + H1_DELTA)
    l3_68 = out68["layers"]["L3"]
    assert l3_68["acceptance"]["counts"]["68"] >= 8
    assert l3_68["acceptance"]["counts"]["80"] < 8
    assert l3_68["acceptance"]["states"]["68+8h->80"]["active"] is True
    assert l3_68["setup"] == "68+8H → 80"
    assert l3_68["status_label"] == "PRIMARY"
    assert l3_68["invalidation"] == "4305.00"  # m1_50
    assert l3_68["target"] == "4302.00"  # m1_80

    # Close 4301.50: beyond 80 (4302) but not beyond 100 (4300).
    rec80 = series_with_m2_close("4301.50", 12)
    out80 = structure_at(rec80, m2_slots[11] + H1_DELTA)
    l3_80 = out80["layers"]["L3"]
    assert l3_80["acceptance"]["counts"]["80"] >= 8
    assert l3_80["acceptance"]["counts"]["100"] < 8
    assert l3_80["acceptance"]["states"]["80+8h->100"]["active"] is True
    assert l3_80["acceptance"]["states"]["68+8h->80"]["active"] is False
    assert l3_80["setup"] == "80+8H → 100"
    assert l3_80["invalidation"] == "4303.20"  # m1_68
    assert l3_80["target"] == "4300.00"  # m1_100

    # 24 consecutive closes beyond 80 -> strong promotion 80+24H -> 100.
    rec80s = series_with_m2_close("4301.50", 28)
    out80s = structure_at(rec80s, m2_slots[27] + H1_DELTA)
    l3_80s = out80s["layers"]["L3"]
    assert l3_80s["acceptance"]["counts"]["80"] >= 24
    assert l3_80s["acceptance"]["states"]["80+24h->100"]["active"] is True
    assert l3_80s["setup"] == "80+24H → 100"
    assert l3_80s["status_label"] == "STRONG PROMOTION"

    # Close 4297.50: beyond 120 (4298) but not beyond 132 (4296.80).
    rec120 = series_with_m2_close("4297.50", 12)
    out120 = structure_at(rec120, m2_slots[11] + H1_DELTA)
    l3_120 = out120["layers"]["L3"]
    assert l3_120["acceptance"]["counts"]["120"] >= 8
    assert l3_120["acceptance"]["counts"]["132"] < 8
    assert l3_120["acceptance"]["states"]["120+8h->132"]["active"] is True
    assert l3_120["setup"] == "120+8H → 132"
    assert l3_120["invalidation"] == "4300.00"  # m1_100
    assert l3_120["target"] == "4296.80"  # m1_132

    # Close 4295.00: beyond 132 for 8 closes -> 132 DEEP DECISION, no 168.
    rec132 = series_with_m2_close("4295.00", 12)
    out132 = structure_at(rec132, m2_slots[11] + H1_DELTA)
    l3_132 = out132["layers"]["L3"]
    assert l3_132["acceptance"]["states"]["132_decision"]["active"] is True
    assert l3_132["acceptance"]["states"]["132_decision"]["automatic_168"] == "NO"
    assert l3_132["setup"] == "132 DEEP DECISION"
    assert l3_132["status_label"] == "NO AUTO 168"
    assert l3_132["target"] == "168 NOT PROMOTED"
    assert l3_132["status"] == "LOCKED"


def test_ba60_p22_missing_acceptance_bar_resets_consecutive_streak_and_is_reported():
    m2_start = ny(2026, 2, 1, 18)
    m2_slots = [
        slot
        for slot in expected_h1_slots(m2_start, ny(2026, 2, 3, 0))
        if slot.astimezone(NY).month == 2
    ]
    selected = set(m2_slots[:12])
    gap_slot = m2_slots[6]

    def slot_fn(slot):
        if slot in selected:
            return "4290.00", "4310.00", "4303.00", "4303.00"
        return "4300.00", "4310.00", None, None

    records = make_series(
        datetime(2025, 5, 1, tzinfo=UTC),
        m2_slots[11] + H1_DELTA,
        slot_fn=slot_fn,
        drop={gap_slot},
    )
    out = structure_at(records, m2_slots[11] + H1_DELTA)
    l3 = out["layers"]["L3"]
    assert l3["acceptance"]["gaps_detected"] >= 1
    # A missing expected H1 slot breaks the consecutive acceptance streak:
    # no 8-consecutive state is claimed across the gap.
    assert l3["acceptance"]["states"]["68+8h->80"]["active"] is False


def test_ba60_p23_l3_quarter_prior_and_m1_missing_windows():
    # Missing a D1-D11 prior slot -> quarter prior INCOMPLETE and L3 INCOMPLETE.
    prior_slots = []
    for day in expected_trading_days(2026, 1)[:11]:
        prior_slots.extend(expected_h1_slots_for_local_date(day))
    missing_prior = prior_slots[-1]
    records = make_series(
        datetime(2025, 10, 1, tzinfo=UTC),
        ny(2026, 1, 20, 0),
        drop={missing_prior},
    )
    out = structure_at(records, ny(2026, 1, 16, 12))
    l3 = out["layers"]["L3"]
    assert l3["quarter_prior"]["status"] == "INCOMPLETE"
    assert l3["status"] == "INCOMPLETE"
    assert l3["reason"] == "REQUIRED_HISTORICAL_WINDOW_INCOMPLETE"
    assert any(
        w["layer"] == "L3" and w["window"] == "D1-D11 quarter prior"
        for w in out["data_quality"]["missing_required_windows"]
    )


# ---------------------------------------------------------------------------
# States, provider isolation, and no-lookahead
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "when, expected_state",
    [
        ("2026-02-09T05:00:00Z", "BUILDING"),  # Monday Asian session building
        ("2026-02-10T21:00:00Z", "LOCKED"),  # complete sessions, M2
        ("2026-02-16T17:00:00Z", "STALE"),  # Monday new week, data ends Feb 13
    ],
)
def test_ba60_p24_five_states_transitions(complete_series, when, expected_state):
    records = complete_series
    if expected_state == "STALE":
        records = [r for r in complete_series if r.open_time < ny(2026, 2, 14, 0)]
    out = structure_at(records, when)
    assert out["status"] == "AVAILABLE"
    assert out["state"] == expected_state
    assert out["data_quality"]["state"] == expected_state


def test_ba60_p25_unavailable_and_missing_required_windows(complete_series):
    early = structure_at(complete_series, datetime(2025, 5, 1, 0, 30, tzinfo=UTC))
    assert early["status"] == "UNAVAILABLE"
    assert early["state"] == "UNAVAILABLE"
    assert early["reason"] == "NO_COMPLETED_H1_BARS_BY_CUTOFF"
    assert early["layers"]["L1"]["status"] == "UNAVAILABLE"
    assert early["layers"]["L2"]["status"] == "UNAVAILABLE"
    assert early["layers"]["L3"]["status"] == "UNAVAILABLE"
    assert early["layers"]["L1"]["reason"] == "NO_COMPLETED_H1_BARS_BY_CUTOFF"
    assert early["levels"] == []

    missing = structure_at(complete_series, ny(2026, 2, 10, 4))
    assert missing["state"] == "LOCKED"
    assert missing["data_quality"]["missing_required_windows"] == []


def test_ba60_p26_provider_mixing_fails_closed(complete_series):
    mixed = list(complete_series)
    mixed[-1] = flat_record(
        mixed[-1].open_time,
        "4300.00",
        "4310.00",
        provider="mt5_xauusd_pro",
    )
    out = compute_gold_structure(
        mixed,
        cutoff=ny(2026, 2, 10, 4),
        provider=None,
        available_providers=("dukascopy", "mt5_xauusd_pro"),
    )
    assert out["status"] == "UNAVAILABLE"
    assert out["reason"] == "MIXED_PROVIDERS"
    assert out["available_providers"] == ["dukascopy", "mt5_xauusd_pro"]

    out_selected = compute_gold_structure(
        mixed,
        cutoff=ny(2026, 2, 10, 4),
        provider="dukascopy",
        available_providers=("dukascopy", "mt5_xauusd_pro"),
    )
    assert out_selected["status"] == "UNAVAILABLE"
    assert out_selected["reason"] == "MIXED_PROVIDERS"


def test_ba60_p27_prefix_equivalence_and_modified_future_no_lookahead(complete_series):
    for when in (
        ny(2026, 2, 9, 0),  # inside Asian session
        ny(2026, 2, 9, 12),  # inside Monday Range
        ny(2026, 2, 10, 16),  # after Tuesday checkpoint, M2
    ):
        full = structure_at(complete_series, when)
        moment = when
        prefix = [r for r in complete_series if r.close_time <= moment]
        prefix_out = structure_at(prefix, moment)
        assert json.dumps(full, sort_keys=True) == json.dumps(prefix_out, sort_keys=True), when

        # Deliberately modify future observations after the cutoff.  Nothing
        # visible at the cutoff may change.
        future = copy.deepcopy(complete_series)
        mutated = False
        for index, record in enumerate(future):
            if record.close_time > moment:
                future[index] = flat_record(
                    record.open_time,
                    "100.00",
                    "200.00",
                    provider=record.provider_id,
                    open_="150.00",
                    close="190.00",
                )
                mutated = True
        assert mutated
        future_out = structure_at(future, moment)
        assert json.dumps(full, sort_keys=True) == json.dumps(future_out, sort_keys=True), when

        # And every bar used by the evaluation closed at or before the cutoff.
        assert full["evaluation_bar"]["close_time"] <= moment.isoformat().replace("+00:00", "Z")
        for level in full["levels"]:
            assert "price" in level
