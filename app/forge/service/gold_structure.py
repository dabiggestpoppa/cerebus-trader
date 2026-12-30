"""XAU Gold calculations — L1 / L2 / L3 structural state (BA-59, BA-60).

Implements the *supported* calculations from the frozen CEREBUS Gold sources:

* ``corpus/models/xau/CEREBUS_XAU_FINAL_MODEL_FREEZE_V1.md``
* ``corpus/indicators/xau/CEREBUS_XAU_L1_L2_L3_FINAL_V1.pine``
* ``corpus/canonical/models/XAU_GAME_L1_L2_L3_MODEL_CARD_V1.md``
* ``corpus/canonical/setups/XAU_QUARTER_ZONE_OPERATOR_CARD_V1.md``

Rules are evaluated chronologically on completed H1 observations in the
frozen America/New_York clock.  BA-60 adds:

* explicit provider selection (never mixes providers);
* implied-completion cutoff (only bars with ``close_time <= cutoff``);
* required-window completeness for Asian sessions, Monday Range, 26-week
  lookback, D1-D3 seed, D1-D11 quarter prior, full M1 month and H1 acceptance
  streaks;
* five-state vocabulary (BUILDING / LOCKED / STALE / INCOMPLETE / UNAVAILABLE);
* preserved canonical distinction: Monday London Range is an explicit
  canonical gap and is never substituted by the Gold Monday Range.

No new threshold, statistic or trading rule is invented here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from statistics import median
from typing import Any, Sequence
from zoneinfo import ZoneInfo

from app.forge.service.gold_calendar import (
    H1_DELTA,
    NY,
    asian_session_date_for_bar,
    expected_asian_session_m5_slots,
    expected_asian_session_slots,
    expected_h1_slots,
    expected_h1_slots_ny,
    expected_monday_range_slots,
    expected_month_slots,
    expected_quarter_prior_slots,
    expected_quarter_seed_slots,
    expected_trading_days,
    expected_h1_slots_for_local_date,
    holiday_kind,
    in_asian_session,
    in_monday_range,
    monday_range_week_key,
)

__all__ = [
    "GoldBar",
    "GoldStructureService",
    "compute_gold_structure",
    "GOLD_STRUCTURE_CONTRACT",
    "GOLD_CALCULATION_REQUIREMENTS",
    "GOLD_MODEL_CARD",
    "GOLD_SOURCES",
]

GOLD_STRUCTURE_CONTRACT = "BA60_GOLD_STRUCTURE_V1"
UTC = timezone.utc

# -- frozen thresholds from the Pine source (no invented values) -----------
L1_T1_MAX = Decimal("32.0")
L1_T2_MAX = Decimal("58.0")
L1_T3_MAX = Decimal("95.0")
L1_REL_LOOKBACK = 20
L1_REL_UNDER_MAX = Decimal("0.75")
L1_REL_NORMAL_MAX = Decimal("1.25")
M5_DELTA = timedelta(minutes=5)

L2_T1_MAX = Decimal("18.13")
L2_T2_MAX = Decimal("51.70")
L2_NORMAL_LOOKBACK = 26
L2_UNDER_MAX = Decimal("0.411")
L2_NORMAL_MAX = Decimal("0.765")

_PROMOTION_AGE_HOURS = Decimal("8")

QUARTER_SCALE = {
    "Q50": Decimal("1.72"),
    "Q75": Decimal("2.23"),
    "Q90": Decimal("2.80"),
}

GOLD_SOURCES: tuple[str, ...] = (
    "corpus/models/xau/CEREBUS_XAU_FINAL_MODEL_FREEZE_V1.md",
    "corpus/indicators/xau/CEREBUS_XAU_L1_L2_L3_FINAL_V1.pine",
    "corpus/canonical/models/XAU_GAME_L1_L2_L3_MODEL_CARD_V1.md",
    "corpus/canonical/setups/XAU_QUARTER_ZONE_OPERATOR_CARD_V1.md",
)

GOLD_MODEL_CARD = {
    "model_id": "XAU.GAME.L1_L2_L3.V1",
    "canonical_model_id": "MOD.XAU.GAME.L1_L2_L3.V1",
    "model_version": "V1",
    "aliases": ["XAU.GAME.L1_L2_L3.V1", "MOD.XAU.GAME.L1_L2_L3.V1", "XAU.GAME"],
    "status": "CANONICAL_FROZEN_FAMILY",
    "doctrine": "L3 defines destination and scale. L2 defines opportunity and path. L1 defines execution.",
}

GOLD_CALCULATION_REQUIREMENTS: dict[str, Any] = {
    "evaluation_basis": "Completed H1 bars in the America/New_York clock drive L2/L3 and the L1 structural interface; completed verified M5 bars refine the L1 19:00-03:00 NY Asian range and its final 02:55 candle without manufacturing M1.",
    "h1_sufficient": [
        "L1 Asian session range, 32/58/95 absolute tiers, 20-session median relative state and extension levels",
        "L1 setup/action/invalidation text computed from the daily/Asian range state",
        "L2 Monday Range (Sunday 17:00 -> Monday 17:00 NY), weekly tier, weekly consumption, location thirds and Tuesday 15:00 NY checkpoint",
        "L3 D1-D3 seed, D2-D11 quarter prior, full-M1 range/geometry, M1 25/50/68/80/100/110/120/132/168 levels, quarter projections",
        "L3 H1 acceptance counters beyond 68/80/100/120/132 and the promoted 68/80/120/132 states",
        "L3 Seed Break / Seed Reload / M3 continuation trigger detection from completed H1 closes/high-low ranges",
    ],
    "m5_supported_when_verified": [
        "L1 Asian session range 19:00-03:00 America/New_York from completed M5 observations",
        "L1 final M5 candle opening at 02:55 America/New_York and session completeness over expected M5 slots",
        "M5 evidence availability and latest completed M5 candle at the cutoff",
        "Propagation of quarantined M5 timestamp gaps into L1 session completeness and aggregated H1/H4/D1 buckets",
    ],
    "m5_required_not_evaluated": [
        "L1 'M5 RE-ENTRY' confirmation predicate: frozen Pine names the action but gives no numerical M5 predicate, so H1 structure is never reported as M5 confirmation and entry eligibility stays NOT_ELIGIBLE",
        "Quarter-zone operator entry confirmation (requires a canonical quarter mapping and 5-minute close rule; mapping is not materialised)",
        "Any intrabar touch/rejection sequence used by a manual operator",
    ],
    "not_computed": [
        "M1 candles manufactured from M5 data (forbidden)",
        "Quarter-zone ladder price, completion probabilities or trade win rates",
        "Monday London Range limits (canonical gap GAP-2; not substituted by Monday Range)",
    ],
}

_LIMITATIONS: tuple[str, ...] = (
    "Calculations use one recorded provider's completed bars; completed M5 bars refine L1 Asian range and final candle when present, otherwise L1 stays H1-based; no live feed.",
    "The frozen Pine 'M5 RE-ENTRY' label has no numerical M5 confirmation predicate; H1 rekey recognition is structural only and never implies M5 confirmation or entry eligibility.",
    "Quarter-zone mapping and ladder are not canonically materialised; no quarter-zone entry price is emitted.",
    "Quarter zone ladder and quarter mapping are not canonically materialised; no quarter-zone entry price is emitted.",
    "Completion statistics are research context, not trade probabilities.",
    "Monday London Range is unavailable (canonical gap GAP-2); the Gold Monday Range is never substituted for it.",
)

_Q = Decimal("0.01")


def _d(value: Any) -> Decimal:
    return Decimal(str(value)).quantize(_Q, rounding=ROUND_HALF_UP)


def _fmt(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return format(value.quantize(_Q, rounding=ROUND_HALF_UP), "f")


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _parse_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        moment = value
    else:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


@dataclass(frozen=True)
class GoldBar:
    open_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    duration: timedelta = H1_DELTA

    @property
    def close_time(self) -> datetime:
        return self.open_time + self.duration


def _median(values: Sequence[Decimal]) -> Decimal | None:
    if not values:
        return None
    return Decimal(median(values))


def _level_pct(edge: Decimal, m1_range: Decimal, direction: int, pct: str) -> Decimal:
    return edge - Decimal(direction) * m1_range * Decimal(pct) / Decimal(100)


def _level_ext(edge: Decimal, m1_range: Decimal, direction: int, mult: str) -> Decimal:
    return edge + Decimal(direction) * m1_range * Decimal(mult)


def _parse_bars(
    records: Sequence[Any], *, duration: timedelta = H1_DELTA
) -> list[GoldBar]:
    bars: list[GoldBar] = []
    for record in records:
        if isinstance(record, GoldBar):
            bars.append(record)
            continue
        def _get(name: str, alt: str | None = None) -> Any:
            if isinstance(record, dict):
                if name in record:
                    return record[name]
                the_alt = alt or name
                return record.get(the_alt)
            if hasattr(record, name):
                return getattr(record, name)
            return getattr(record, alt or name)

        opened = _get("open_time", "open_time")
        if isinstance(opened, str):
            opened = _parse_datetime(opened)
        elif opened.tzinfo is None:
            opened = opened.replace(tzinfo=UTC)
        bars.append(
            GoldBar(
                open_time=opened.astimezone(UTC),
                open=_d(_get("open_price", "open")),
                high=_d(_get("high_price", "high")),
                low=_d(_get("low_price", "low")),
                close=_d(_get("close_price", "close")),
                duration=duration,
            )
        )
    bars.sort(key=lambda bar: bar.open_time)
    return bars


def _completeness(
    expected: Sequence[datetime], present: Sequence[datetime] | set[datetime]
) -> dict[str, Any]:
    have = {slot.astimezone(UTC) for slot in present}
    expected_utc = [slot.astimezone(UTC) for slot in expected]
    missing = [slot for slot in expected_utc if slot not in have]
    return {
        "expected_slots": len(expected_utc),
        "present_slots": len(expected_utc) - len(missing),
        "missing_slots": len(missing),
        "complete": bool(expected_utc) and not missing,
        "missing_slot_samples": [_iso(slot) for slot in missing[:8]],
    }


def _unavailable_payload(
    *,
    instrument_id: str,
    timeframe: str,
    provider: str | None,
    available_providers: Sequence[str],
    reason: str,
    cutoff: datetime | None,
    source_note: str | None,
    replay_cursor: dict[str, Any] | None,
) -> dict[str, Any]:
    message_by_reason = {
        "NO_RECORDED_H1_BARS": "No recorded H1 observations exist for the selected provider.",
        "NO_COMPLETED_H1_BARS_BY_CUTOFF": "No H1 bar had completed at or before the selected cutoff.",
        "MIXED_PROVIDERS": "Historical observations from multiple providers cannot be combined; select one provider.",
        "PROVIDER_SELECTION_REQUIRED": "More than one historical provider exists; select one explicitly.",
        "PROVIDER_NOT_AVAILABLE": "The requested provider has no recorded H1 observations.",
    }
    return {
        "contract": GOLD_STRUCTURE_CONTRACT,
        "status": "UNAVAILABLE",
        "state": "UNAVAILABLE",
        "reason": reason,
        "reason_text": message_by_reason.get(reason, "The requested historical evaluation is unavailable."),
        "instrument_id": instrument_id,
        "provider": provider,
        "available_providers": list(available_providers),
        "timeframe": timeframe,
        "clock": "America/New_York",
        "cutoff": _iso(cutoff) if cutoff is not None else None,
        "replay_cursor": replay_cursor,
        "data_quality": {
            "state": "UNAVAILABLE",
            "reason": reason,
            "stale": False,
            "missing_required_windows": [],
        },
        "layers": {
            "L1": {"status": "UNAVAILABLE", "reason": reason},
            "L2": {"status": "UNAVAILABLE", "reason": reason},
            "L3": {"status": "UNAVAILABLE", "reason": reason},
        },
        "levels": [],
        "sources": list(GOLD_SOURCES),
        "limitations": list(_LIMITATIONS),
        "calculation_requirements": GOLD_CALCULATION_REQUIREMENTS,
        "model_card": dict(GOLD_MODEL_CARD),
        "monday_london_range": {
            "status": "UNAVAILABLE",
            "reason": "CANONICAL_GAP_LONDON_MLR",
            "note": "Monday London Range has no canonical bounds (GAP-2) and is never substituted by Monday Range.",
        },
        "source_note": source_note,
    }


def _replay_cursor_from_bars(
    bars: Sequence[GoldBar], *, cutoff: datetime, provider: str | None, available_providers: Sequence[str]
) -> dict[str, Any]:
    last = bars[-1] if bars else None
    previous = bars[-2] if len(bars) >= 2 else None
    return {
        "cutoff": _iso(cutoff),
        "evaluation_bar": (
            {"open_time": _iso(last.open_time), "close_time": _iso(last.close_time)}
            if last is not None
            else None
        ),
        "first_bar": _iso(bars[0].open_time) if bars else None,
        "last_bar": _iso(last.open_time) if last else None,
        "previous_eval_close": _iso(previous.close_time) if previous else None,
        "next_eval_close": None,
        "provider": provider,
        "available_providers": list(available_providers),
        "timeframe": "H1",
    }


class _AsianSession(dict):
    pass


def compute_gold_structure(
    records: Sequence[Any],
    *,
    instrument_id: str = "XAUUSD",
    timeframe: str = "H1",
    provider: str | None = None,
    source_note: str | None = None,
    cutoff: datetime | None = None,
    available_providers: Sequence[str] = (),
    replay_cursor: dict[str, Any] | None = None,
    m5_records: Sequence[Any] = (), 
) -> dict[str, Any]:
    """Compute the supported Gold L1/L2/L3 structural state from H1 bars.

    Completed H1 bars drive L2/L3 and the L1 structural interface.  When
    verified completed M5 records for the same provider are supplied, L1
    Asian ranges use the canonical 19:00-03:00 NY M5 session and its final
    M5 candle (02:55 NY open); H1-only providers retain their H1 L1 path.
    """

    if timeframe != "H1":
        return _unavailable_payload(
            instrument_id=instrument_id,
            timeframe=timeframe,
            provider=provider,
            available_providers=available_providers,
            reason="H1_REQUIRED",
            cutoff=cutoff,
            source_note=source_note,
            replay_cursor=replay_cursor,
        )

    record_providers = {
        str(getattr(record, "provider_id", "") or getattr(record, "provider", ""))
        for record in records
        if str(getattr(record, "provider_id", "") or getattr(record, "provider", ""))
    }
    if len(record_providers) > 1:
        return _unavailable_payload(
            instrument_id=instrument_id,
            timeframe=timeframe,
            provider=provider,
            available_providers=available_providers or sorted(record_providers),
            reason="MIXED_PROVIDERS",
            cutoff=cutoff,
            source_note=source_note,
            replay_cursor=replay_cursor,
        )
    if provider is None and record_providers:
        provider = next(iter(record_providers))
    if provider is not None and record_providers and record_providers != {provider}:
        return _unavailable_payload(
            instrument_id=instrument_id,
            timeframe=timeframe,
            provider=provider,
            available_providers=available_providers or sorted(record_providers),
            reason="MIXED_PROVIDERS",
            cutoff=cutoff,
            source_note=source_note,
            replay_cursor=replay_cursor,
        )

    all_bars = _parse_bars(records)
    if cutoff is not None:
        cutoff_dt = _parse_datetime(cutoff)
    elif all_bars:
        cutoff_dt = all_bars[-1].close_time
    else:
        cutoff_dt = datetime.now(UTC)

    bars = [bar for bar in all_bars if bar.close_time <= cutoff_dt]
    m5_input: list[Any] = []
    for record in m5_records:
        rec_provider = str(
            getattr(record, "provider_id", "") or getattr(record, "provider", "")
            or (record.get("provider_id") or record.get("provider") if isinstance(record, dict) else "")
        )
        if provider is not None and rec_provider and rec_provider != provider:
            continue
        m5_input.append(record)
    m5_all_bars = _parse_bars(m5_input, duration=M5_DELTA) if m5_input else []
    m5_bars = [bar for bar in m5_all_bars if bar.close_time <= cutoff_dt]
    if not all_bars:
        return _unavailable_payload(
            instrument_id=instrument_id,
            timeframe=timeframe,
            provider=provider,
            available_providers=available_providers,
            reason="NO_RECORDED_H1_BARS",
            cutoff=cutoff_dt,
            source_note=source_note,
            replay_cursor=replay_cursor,
        )
    if not bars:
        return _unavailable_payload(
            instrument_id=instrument_id,
            timeframe=timeframe,
            provider=provider,
            available_providers=available_providers,
            reason="NO_COMPLETED_H1_BARS_BY_CUTOFF",
            cutoff=cutoff_dt,
            source_note=source_note,
            replay_cursor=replay_cursor,
        )

    cursor = replay_cursor or _replay_cursor_from_bars(
        bars, cutoff=cutoff_dt, provider=provider, available_providers=available_providers
    )

    last = bars[-1]
    last_ny = last.open_time.astimezone(NY)
    cutoff_ny = cutoff_dt.astimezone(NY)

    # Expected completed slots strictly after the last stored bar and closing
    # at or before the selected cutoff: their presence means the stored series
    # is stale relative to the cutoff.
    expected_after = tuple(
        slot
        for slot in expected_h1_slots(last.close_time, cutoff_dt)
        if slot + H1_DELTA <= cutoff_dt
    )
    stale = bool(expected_after)

    present_all: set[datetime] = set()
    seen_slots: set[datetime] = set()

    # ------------------------------------------------------------------ pass
    quarter_key: tuple[int, int] | None = None
    q_trade_day = 0
    q_first_open: Decimal | None = None
    d2_open: Decimal | None = None
    quarter_prior_dir = 0
    quarter_prior_locked = False
    quarter_prior_locked_day: int | None = None
    quarter_prior_complete_at_lock: bool | None = None
    seed_high: Decimal | None = None
    seed_low: Decimal | None = None
    seed_open: Decimal | None = None
    seed_close: Decimal | None = None
    seed_range: Decimal | None = None
    seed_dir = 0
    seed_locked = False
    seed_complete_at_lock: bool | None = None
    m1_high_work: Decimal | None = None
    m1_low_work: Decimal | None = None
    m1_open: Decimal | None = None
    m1_close: Decimal | None = None
    m1_high: Decimal | None = None
    m1_low: Decimal | None = None
    m1_range: Decimal | None = None
    m1_dir = 0
    m1_locked = False
    m1_complete_at_lock: bool | None = None
    acc = {"68": 0, "80": 0, "100": 0, "120": 0, "132": 0}
    seed_break_triggered = False
    seed_reload_visited = False
    seed_reload_triggered = False
    seed_reload_invalidated = False
    seed_break_invalidated = False
    seed_dates: set[date] = set()
    seed_last_bar: GoldBar | None = None
    seed_break_bar_open: datetime | None = None
    seed_revisit_bar_open: datetime | None = None
    seed_established_event: dict[str, Any] | None = None
    seed_break_event: dict[str, Any] | None = None
    seed_revisit_event: dict[str, Any] | None = None
    seed_recovery_event: dict[str, Any] | None = None
    seed_completion_event: dict[str, Any] | None = None
    seed_reload_invalidation_event: dict[str, Any] | None = None
    seed_break_invalidation_event: dict[str, Any] | None = None
    m3_continuation_triggered = False
    last_ny_date: date | None = None
    prev_close: Decimal | None = None
    prev_month_pos: int | None = None
    acceptance_gaps: list[dict[str, Any]] = []

    # L1 Asian sessions
    asian_in_prev = False
    asian_work: dict[str, Any] | None = None
    asian_locked: list[dict[str, Any]] = []
    last_locked_asian: dict[str, Any] | None = None
    building_asian: dict[str, Any] | None = None

    def finalize_asian(work: dict[str, Any]) -> None:
        nonlocal last_locked_asian
        expected = expected_asian_session_slots(work["session_date"])
        completeness = _completeness(expected, work["slots"])
        session = {
            "session_date": work["session_date"],
            "high": work["high"],
            "low": work["low"],
            "size": work["high"] - work["low"],
            "complete": completeness["complete"],
            "completeness": completeness,
        }
        asian_locked.append(session)
        last_locked_asian = session

    # L2 weekly tracking
    weeks: dict[date, dict[str, Any]] = {}
    week_order: list[date] = []
    current_week_key: date | None = None
    in_mr_prev = False

    def week_entry(week_key: date) -> dict[str, Any]:
        entry = weeks.get(week_key)
        if entry is None:
            entry = {
                "week_key": week_key,
                "bars": [],
                "week_hi": None,
                "week_lo": None,
                "mr_slots": set(),
                "mr_started": False,
                "mr_ended": False,
                "mr_ended_at": None,
                "mr_work_hi": None,
                "mr_work_lo": None,
            }
            weeks[week_key] = entry
            week_order.append(week_key)
        return entry

    previous_bar: GoldBar | None = None

    for bar in bars:
        ny = bar.open_time.astimezone(NY)
        ny_date = ny.date()
        weekday = ny.weekday()
        month = ny.month
        month_pos = ((month - 1) % 3) + 1
        quarter_num = (month - 1) // 3 + 1
        q_key = (ny.year, quarter_num)
        present_all.add(bar.open_time)
        seen_slots.add(bar.open_time)

        # Detect expected H1 slots missing between consecutive stored bars;
        # used to reset consecutive acceptance counters.
        gap_resets_acceptance = False
        gap_slots: tuple[datetime, ...] = ()
        if previous_bar is not None and bar.open_time > previous_bar.open_time + H1_DELTA:
            gap_slots = expected_h1_slots(
                previous_bar.open_time + H1_DELTA, bar.open_time
            )
            if gap_slots:
                gap_resets_acceptance = True
                if m1_locked:
                    acceptance_gaps.append(
                        {
                            "after": _iso(previous_bar.open_time),
                            "before": _iso(bar.open_time),
                            "missing_expected_slots": len(gap_slots),
                        }
                    )

        # -- L1 Asian session ------------------------------------------------
        in_asian = in_asian_session(bar.open_time)
        session_date = asian_session_date_for_bar(bar.open_time)
        if in_asian:
            if asian_in_prev and asian_work is not None and session_date != asian_work["session_date"]:
                # No outside-session bar separated two sessions: the prior
                # session cannot be finalized by the Pine transition rule and
                # is recorded as incomplete rather than merged silently.
                finalize_asian(asian_work)
                asian_work = None
                asian_in_prev = False
            if not asian_in_prev:
                asian_work = {
                    "session_date": session_date,
                    "high": bar.high,
                    "low": bar.low,
                    "slots": {bar.open_time},
                }
                asian_in_prev = True
            else:
                assert asian_work is not None
                asian_work["high"] = max(asian_work["high"], bar.high)
                asian_work["low"] = min(asian_work["low"], bar.low)
                asian_work["slots"].add(bar.open_time)
        else:
            if asian_in_prev and asian_work is not None:
                finalize_asian(asian_work)
                asian_work = None
            asian_in_prev = False

        # -- L2 weekly buckets / Monday Range --------------------------------
        w_key = monday_range_week_key(bar.open_time)
        if w_key != current_week_key:
            current_week_key = w_key
        week = week_entry(w_key)
        week["bars"].append(bar)
        week["week_hi"] = bar.high if week["week_hi"] is None else max(week["week_hi"], bar.high)
        week["week_lo"] = bar.low if week["week_lo"] is None else min(week["week_lo"], bar.low)
        in_mr = in_monday_range(bar.open_time)
        if in_mr:
            week["mr_started"] = True
            week["mr_slots"].add(bar.open_time)
            week["mr_work_hi"] = (
                bar.high if week["mr_work_hi"] is None else max(week["mr_work_hi"], bar.high)
            )
            week["mr_work_lo"] = (
                bar.low if week["mr_work_lo"] is None else min(week["mr_work_lo"], bar.low)
            )
        elif in_mr_prev and week["mr_started"] and not week["mr_ended"]:
            week["mr_ended"] = True
            week["mr_ended_at"] = bar.open_time
        in_mr_prev = in_mr

        # -- L3 quarter state ------------------------------------------------
        if q_key != quarter_key:
            quarter_key = q_key
            q_trade_day = 0
            q_first_open = None
            d2_open = None
            quarter_prior_dir = 0
            quarter_prior_locked = False
            quarter_prior_locked_day = None
            quarter_prior_complete_at_lock = None
            seed_high = seed_low = seed_open = seed_close = seed_range = None
            seed_dir = 0
            seed_locked = False
            seed_complete_at_lock = None
            m1_high_work = m1_low_work = m1_open = m1_close = None
            m1_high = m1_low = m1_range = None
            m1_dir = 0
            m1_locked = False
            m1_complete_at_lock = None
            acc = {"68": 0, "80": 0, "100": 0, "120": 0, "132": 0}
            seed_break_triggered = False
            seed_reload_visited = False
            seed_reload_triggered = False
            seed_reload_invalidated = False
            seed_break_invalidated = False
            seed_dates = set()
            seed_last_bar = None
            seed_break_bar_open = None
            seed_revisit_bar_open = None
            seed_established_event = None
            seed_break_event = None
            seed_revisit_event = None
            seed_recovery_event = None
            seed_completion_event = None
            seed_reload_invalidation_event = None
            seed_break_invalidation_event = None
            m3_continuation_triggered = False
            last_ny_date = None
            prev_month_pos = None

        # A new NY weekday in the quarter's first month counts once.
        if month_pos == 1 and ny_date != last_ny_date and weekday < 5:
            q_trade_day += 1
            if q_trade_day == 1:
                q_first_open = bar.open
                seed_open = bar.open
                m1_open = bar.open
            if q_trade_day == 2:
                d2_open = bar.open
            if 1 <= q_trade_day <= 3:
                seed_dates.add(ny_date)
            if q_trade_day == 4 and not seed_locked and seed_high is not None and seed_low is not None:
                seed_range = seed_high - seed_low
                seed_dir = 1 if (seed_close is not None and seed_open is not None and seed_close >= seed_open) else -1
                seed_locked = True
                expected = expected_quarter_seed_slots(ny.year, quarter_num)
                seed_complete_at_lock = _completeness(expected, seen_slots)["complete"]
                seed_established_event = (
                    {
                        "event": "SEED_ESTABLISHED",
                        "timestamp": _iso(seed_last_bar.close_time) if seed_last_bar is not None else _iso(bar.open_time),
                        "candle_open": _iso(seed_last_bar.open_time) if seed_last_bar is not None else None,
                        "candle_close": _iso(seed_last_bar.close_time) if seed_last_bar is not None else None,
                        "evidence": {
                            "seed_dates": sorted(day.isoformat() for day in seed_dates),
                            "high": _fmt(seed_high),
                            "low": _fmt(seed_low),
                            "range": _fmt(seed_range),
                            "open": _fmt(seed_open),
                            "close": _fmt(seed_close),
                            "direction": "BULL" if seed_dir == 1 else "BEAR",
                            "directional_edge": _fmt(seed_high if seed_dir == 1 else seed_low),
                        },
                    }
                    if seed_complete_at_lock
                    else None
                )
            if q_trade_day == 12 and not quarter_prior_locked and d2_open is not None and prev_close is not None:
                quarter_prior_dir = 1 if prev_close >= d2_open else -1
                quarter_prior_locked = True
                quarter_prior_locked_day = q_trade_day
                expected = expected_quarter_prior_slots(ny.year, quarter_num)
                quarter_prior_complete_at_lock = _completeness(expected, seen_slots)["complete"]
        if ny_date != last_ny_date:
            last_ny_date = ny_date

        if month_pos == 1:
            m1_high_work = bar.high if m1_high_work is None else max(m1_high_work, bar.high)
            m1_low_work = bar.low if m1_low_work is None else min(m1_low_work, bar.low)
            if 1 <= q_trade_day <= 3 and ny_date in seed_dates:
                seed_high = bar.high if seed_high is None else max(seed_high, bar.high)
                seed_low = bar.low if seed_low is None else min(seed_low, bar.low)
                seed_close = bar.close
                seed_last_bar = bar

        if (
            month_pos == 2
            and prev_month_pos == 1
            and not m1_locked
            and m1_high_work is not None
            and m1_low_work is not None
        ):
            m1_high = m1_high_work
            m1_low = m1_low_work
            m1_range = m1_high - m1_low
            m1_close = prev_close
            m1_dir = (
                1
                if (m1_close is not None and m1_open is not None and m1_close >= m1_open)
                else -1
            )
            m1_locked = True
            m1_month = (quarter_num - 1) * 3 + 1
            expected = expected_month_slots(ny.year, m1_month)
            m1_complete_at_lock = _completeness(expected, seen_slots)["complete"]
        prev_month_pos = month_pos

        seed_dir_edge = (
            (seed_high if seed_dir == 1 else seed_low) if seed_locked else None
        )
        seed_opp_edge = (
            (seed_low if seed_dir == 1 else seed_high) if seed_locked else None
        )
        seed25 = seed50 = seed68 = seed_x25 = seed_x50 = None
        if seed_locked and seed_range is not None and seed_dir_edge is not None:
            seed25 = seed_dir_edge - Decimal(seed_dir) * seed_range * Decimal("0.25")
            seed50 = seed_dir_edge - Decimal(seed_dir) * seed_range * Decimal("0.50")
            seed68 = seed_dir_edge - Decimal(seed_dir) * seed_range * Decimal("0.68")
            seed_x25 = seed_dir_edge + Decimal(seed_dir) * seed_range * Decimal("0.25")
            seed_x50 = seed_dir_edge + Decimal(seed_dir) * seed_range * Decimal("0.50")

        # Seed events are evaluated chronologically on completed H1 bars.
        # The break close, revisit range and recovery close each carry their
        # own candle.  An earlier close (including the break close) can never
        # satisfy a later revisit's recovery requirement.
        if seed_locked and seed_complete_at_lock and month_pos == 1:
            if not seed_break_triggered and seed_dir_edge is not None:
                broke = (seed_dir == 1 and bar.close > seed_dir_edge) or (
                    seed_dir == -1 and bar.close < seed_dir_edge
                )
                if broke:
                    seed_break_triggered = True
                    seed_break_bar_open = bar.open_time
                    seed_break_event = {
                        "event": "DIRECTIONAL_BREAK",
                        "timestamp": _iso(bar.close_time),
                        "candle_open": _iso(bar.open_time),
                        "candle_close": _iso(bar.close_time),
                        "evidence": {
                            "close": _fmt(bar.close),
                            "directional_edge": _fmt(seed_dir_edge),
                            "direction": "BULL" if seed_dir == 1 else "BEAR",
                        },
                    }
            if (
                seed_break_triggered
                and not seed_reload_triggered
                and not seed_reload_invalidated
                and seed25 is not None
                and seed50 is not None
                and seed68 is not None
                and seed_break_bar_open is not None
                and bar.open_time > seed_break_bar_open
            ):
                if seed_dir == 1:
                    visited = bar.low <= seed25 and bar.high >= seed50
                else:
                    visited = bar.high >= seed25 and bar.low <= seed50
                if visited and not seed_reload_visited:
                    seed_reload_visited = True
                    seed_revisit_bar_open = bar.open_time
                    seed_revisit_event = {
                        "event": "RELOAD_REVISIT",
                        "timestamp": _iso(bar.close_time),
                        "candle_open": _iso(bar.open_time),
                        "candle_close": _iso(bar.close_time),
                        "evidence": {
                            "high": _fmt(bar.high),
                            "low": _fmt(bar.low),
                            "close": _fmt(bar.close),
                            "zone_low": _fmt(min(seed25, seed50)),
                            "zone_high": _fmt(max(seed25, seed50)),
                            "qualifying_revisit": True,
                        },
                    }
                if seed_reload_visited:
                    invalidated = (
                        bar.close < seed68 if seed_dir == 1 else bar.close > seed68
                    )
                    recovered25 = (
                        bar.close > seed25 if seed_dir == 1 else bar.close < seed25
                    )
                    if invalidated:
                        seed_reload_invalidated = True
                        seed_reload_invalidation_event = {
                            "event": "RELOAD_INVALIDATED",
                            "timestamp": _iso(bar.close_time),
                            "candle_open": _iso(bar.open_time),
                            "candle_close": _iso(bar.close_time),
                            "evidence": {
                                "close": _fmt(bar.close),
                                "invalidation_68": _fmt(seed68),
                                "direction": "BULL" if seed_dir == 1 else "BEAR",
                            },
                        }
                    elif recovered25:
                        seed_reload_triggered = True
                        same_bar = bool(
                            seed_revisit_bar_open is not None
                            and bar.open_time == seed_revisit_bar_open
                        )
                        seed_recovery_event = {
                            "event": "RELOAD_RECOVERY",
                            "timestamp": _iso(bar.close_time),
                            "candle_open": _iso(bar.open_time),
                            "candle_close": _iso(bar.close_time),
                            "evidence": {
                                "close": _fmt(bar.close),
                                "recovery_25": _fmt(seed25),
                                "direction": "BULL" if seed_dir == 1 else "BEAR",
                                "same_bar_as_revisit": same_bar,
                            },
                        }
                        seed_completion_event = {
                            "event": "RELOAD_COMPLETED",
                            "timestamp": _iso(bar.close_time),
                            "candle_open": _iso(bar.open_time),
                            "candle_close": _iso(bar.close_time),
                            "evidence": {
                                "close": _fmt(bar.close),
                                "recovery_25": _fmt(seed25),
                                "same_bar_as_revisit": same_bar,
                            },
                        }
                elif not seed_break_invalidated and (
                    (seed_dir == 1 and bar.close < seed50)
                    or (seed_dir == -1 and bar.close > seed50)
                ):
                    seed_break_invalidated = True
                    seed_break_invalidation_event = {
                        "event": "BREAK_INVALIDATED",
                        "timestamp": _iso(bar.close_time),
                        "candle_open": _iso(bar.open_time),
                        "candle_close": _iso(bar.close_time),
                        "evidence": {
                            "close": _fmt(bar.close),
                            "invalidation_50": _fmt(seed50),
                            "direction": "BULL" if seed_dir == 1 else "BEAR",
                        },
                    }

        # M3 continuation (completed H1 close beyond full-M1 edge).
        if (
            m1_locked
            and m1_complete_at_lock
            and month_pos == 3
            and not m3_continuation_triggered
            and prev_close is not None
        ):
            m1_edge_tmp = m1_high if m1_dir == 1 else m1_low
            if m1_edge_tmp is not None:
                if (m1_dir == 1 and prev_close > m1_edge_tmp) or (
                    m1_dir == -1 and prev_close < m1_edge_tmp
                ):
                    m3_continuation_triggered = True

        # H1 acceptance ladder beyond rekey nodes (Pine uses h1Close[1]).
        if m1_locked and m1_complete_at_lock and prev_close is not None:
            if gap_resets_acceptance:
                acc = {"68": 0, "80": 0, "100": 0, "120": 0, "132": 0}
            else:
                m1_edge_tmp = m1_high if m1_dir == 1 else m1_low
                if m1_edge_tmp is not None and m1_range is not None:
                    for pct in ("68", "80", "100", "120", "132"):
                        level = _level_pct(m1_edge_tmp, m1_range, m1_dir, pct)
                        beyond = prev_close <= level if m1_dir == 1 else prev_close >= level
                        acc[pct] = acc[pct] + 1 if beyond else 0

        prev_close = bar.close
        previous_bar = bar

    building_asian = None
    if asian_in_prev and asian_work is not None:
        expected = expected_asian_session_slots(asian_work["session_date"])
        # A session is finished when its final expected slot closes at or
        # before the selected cutoff, even if the first outside-session bar has
        # not appeared yet (e.g. cutoff exactly at 03:00 NY).  Otherwise it is
        # still BUILDING and must never be finalized as available.
        session_end = max(expected) + H1_DELTA if expected else None
        if session_end is not None and cutoff_dt >= session_end:
            finalize_asian(asian_work)
            asian_work = None
            asian_in_prev = False
        else:
            observed = _completeness(expected, asian_work["slots"])
            building_asian = {
                "session_date": asian_work["session_date"],
                "status": "BUILDING",
                "high": asian_work["high"],
                "low": asian_work["low"],
                "size": asian_work["high"] - asian_work["low"],
                "observed_slots": len(asian_work["slots"]),
                "expected_slots": len(expected),
                "observed_completeness": observed,
            }

    # -- M5 L1 refinement (only when completed verified M5 bars exist) ----
    l1_source_timeframe = "H1"
    m5_l1_sessions: list[dict[str, Any]] = []
    m5_l1_building: dict[str, Any] | None = None
    m5_l1_used = False
    if m5_bars:
        grouped: dict[date, dict[str, Any]] = {}
        for mbar in m5_bars:
            if not in_asian_session(mbar.open_time):
                continue
            sdate = asian_session_date_for_bar(mbar.open_time)
            if sdate is None:
                continue
            entry = grouped.setdefault(
                sdate, {"high": None, "low": None, "slots": {}}
            )
            entry["high"] = mbar.high if entry["high"] is None else max(entry["high"], mbar.high)
            entry["low"] = mbar.low if entry["low"] is None else min(entry["low"], mbar.low)
            entry["slots"][mbar.open_time] = mbar
        locked_m5: list[dict[str, Any]] = []
        for sdate in sorted(grouped):
            entry = grouped[sdate]
            expected_m5 = expected_asian_session_m5_slots(sdate)
            comp_m5 = _completeness(expected_m5, set(entry["slots"]))
            final_open = max(expected_m5) if expected_m5 else None
            final_bar = entry["slots"].get(final_open) if final_open is not None else None
            session_end = (expected_m5[-1] + M5_DELTA) if expected_m5 else None
            base = {
                "session_date": sdate,
                "high": entry["high"],
                "low": entry["low"],
                "size": entry["high"] - entry["low"],
                "complete": comp_m5["complete"],
                "completeness": comp_m5,
                "source": "M5",
                "expected_slots": len(expected_m5),
                "final_candle_expected_open": _iso(final_open) if final_open else None,
                "final_candle_expected_open_ny": final_open.astimezone(NY).strftime("%H:%M") if final_open else None,
                "final_candle_present": final_bar is not None,
                "final_candle": {
                    "open_time": _iso(final_bar.open_time),
                    "close_time": _iso(final_bar.close_time),
                    "open_time_ny": final_bar.open_time.astimezone(NY).isoformat(),
                    "open": _fmt(final_bar.open),
                    "high": _fmt(final_bar.high),
                    "low": _fmt(final_bar.low),
                    "close": _fmt(final_bar.close),
                } if final_bar is not None else None,
            }
            if session_end is not None and cutoff_dt < session_end:
                m5_l1_building = {
                    **base,
                    "status": "BUILDING",
                    "observed_slots": len(entry["slots"]),
                    "observed_completeness": comp_m5,
                }
            else:
                locked_m5.append(base)
        if locked_m5:
            asian_locked = locked_m5
            last_locked_asian = locked_m5[-1]
            m5_l1_sessions = locked_m5
            m5_l1_used = True
            l1_source_timeframe = "M5"
            building_asian = m5_l1_building
        elif m5_l1_building is not None:
            building_asian = m5_l1_building
            l1_source_timeframe = "M5"
            m5_l1_used = True

    def m5_bar_payload(bar: GoldBar | None) -> dict[str, Any] | None:
        if bar is None:
            return None
        return {
            "open_time": _iso(bar.open_time),
            "close_time": _iso(bar.close_time),
            "open_time_ny": bar.open_time.astimezone(NY).isoformat(),
            "open": _fmt(bar.open),
            "high": _fmt(bar.high),
            "low": _fmt(bar.low),
            "close": _fmt(bar.close),
        }

    levels: list[dict[str, Any]] = []

    def add_level(level_id: str, layer: str, label: str, price: Decimal | None, kind: str) -> None:
        if price is None:
            return
        levels.append(
            {
                "level_id": level_id,
                "layer": layer,
                "label": label,
                "price": _fmt(price),
                "kind": kind,
            }
        )

    missing_required_windows: list[dict[str, Any]] = []

    # ------------------------------------------------------------------ L1
    l1: dict[str, Any]
    asian_by_date = {item["session_date"]: item for item in asian_locked}
    required_asian_dates: list[date] = []
    if asian_locked:
        cursor_day = asian_locked[-1]["session_date"]
        while len(required_asian_dates) < L1_REL_LOOKBACK:
            if cursor_day.weekday() < 5 and expected_h1_slots_for_local_date(cursor_day):
                required_asian_dates.append(cursor_day)
            cursor_day -= timedelta(days=1)
        required_asian_dates.sort()
    recent_asian = [
        asian_by_date[day] for day in required_asian_dates if day in asian_by_date
    ]
    missing_asian_sessions = [
        day.isoformat() for day in required_asian_dates if day not in asian_by_date
    ]
    relative_lookback_complete = (
        len(required_asian_dates) == L1_REL_LOOKBACK
        and len(recent_asian) == L1_REL_LOOKBACK
        and all(item["complete"] for item in recent_asian)
    )
    asian_display = last_locked_asian
    if asian_display is not None:
        session_date = asian_display["session_date"]
        ar_hi = asian_display["high"]
        ar_lo = asian_display["low"]
        ar = ar_hi - ar_lo
        l1_completeness = asian_display["completeness"]
        l1_complete = asian_display["complete"]
        l1_tier = (
            1
            if ar <= L1_T1_MAX
            else 2
            if ar <= L1_T2_MAX
            else 3
            if ar <= L1_T3_MAX
            else 0
        )
        complete_ranges = [
            item["size"] for item in recent_asian if item["complete"]
        ]
        ar_normal = _median(complete_ranges) if complete_ranges else None
        ar_relative = (
            (ar / ar_normal)
            if ar_normal is not None and ar_normal > 0 and relative_lookback_complete
            else None
        )
        if not relative_lookback_complete:
            relative_state = "INCOMPLETE" if recent_asian else "BUILDING"
        elif ar_relative is None:
            relative_state = "BUILDING"
        elif ar_relative < L1_REL_UNDER_MAX:
            relative_state = "UNDER"
        elif ar_relative <= L1_REL_NORMAL_MAX:
            relative_state = "NORMAL"
        else:
            relative_state = "OVER"
        ar_mid = (ar_hi + ar_lo) / Decimal(2)
        ar_up132 = ar_hi + ar * Decimal("0.32")
        ar_up168 = ar_hi + ar * Decimal("0.68")
        ar_dn132 = ar_lo - ar * Decimal("0.32")
        ar_dn168 = ar_lo - ar * Decimal("0.68")

        high, low, close = last.high, last.low, last.close
        reject_up = high >= ar_up132 and close < ar_up132
        reject_dn = low <= ar_dn132 and close > ar_dn132
        setup = "WAIT FOR ASIAN LOCK"
        action = "WAIT"
        target: Decimal | None = None
        invalidation: Decimal | None = None
        if not l1_complete:
            setup = "INCOMPLETE DATA — WAIT FOR COMPLETE ASIAN SESSION"
            action = "NO SIGNAL"
        elif l1_tier == 0:
            setup = "DAILY NO-GO"
            action = "USE L2 / L3 CONTEXT"
        elif l1_tier == 1:
            if reject_up:
                setup, action, target, invalidation = (
                    "DEEP RESET — SHORT",
                    "M5 RE-ENTRY",
                    ar_mid,
                    ar_up168,
                )
            elif reject_dn:
                setup, action, target, invalidation = (
                    "DEEP RESET — LONG",
                    "M5 RE-ENTRY",
                    ar_mid,
                    ar_dn168,
                )
            elif close > ar_hi:
                setup, action, target, invalidation = (
                    "COILED SPRING — LONG",
                    "HOLD ABOVE AR HIGH",
                    ar_hi + ar * Decimal("0.50"),
                    ar_mid,
                )
            elif close < ar_lo:
                setup, action, target, invalidation = (
                    "COILED SPRING — SHORT",
                    "HOLD BELOW AR LOW",
                    ar_lo - ar * Decimal("0.50"),
                    ar_mid,
                )
            else:
                setup, action = "COILED SPRING", "WAIT FOR CONFIRMED AR BREAK"
        elif l1_tier == 2:
            if reject_up:
                setup, action, target, invalidation = (
                    "STANDARD REKEY — SHORT",
                    "M5 RE-ENTRY",
                    ar_mid,
                    ar_up168,
                )
            elif reject_dn:
                setup, action, target, invalidation = (
                    "STANDARD REKEY — LONG",
                    "M5 RE-ENTRY",
                    ar_mid,
                    ar_dn168,
                )
            else:
                setup = "STANDARD BREATH"
                if close >= ar_mid:
                    action, target, invalidation = "MID SUPPORT → AR HIGH", ar_hi, ar_dn132
                else:
                    action, target, invalidation = "MID RESIST → AR LOW", ar_lo, ar_up132
        else:
            setup, action, target = "L1-T3 EXHAUSTED", "NO CHASE — REQUIRE RE-ENTRY", ar_mid

        if l1_complete:
            add_level("L1.ASIAN_HIGH", "L1", "Asian High", ar_hi, "range")
            add_level("L1.ASIAN_MID", "L1", "Asian Mid", ar_mid, "pivot")
            add_level("L1.ASIAN_LOW", "L1", "Asian Low", ar_lo, "range")
            add_level("L1.ASIAN_UP32", "L1", "Asian +32%", ar_up132, "extension")
            add_level("L1.ASIAN_DN32", "L1", "Asian -32%", ar_dn132, "extension")

        if building_asian is not None:
            l1_status = "BUILDING"
            l1_reason = "ASIAN_SESSION_IN_PROGRESS"
        elif not l1_complete:
            l1_status = "INCOMPLETE"
            l1_reason = (
                "ASIAN_SESSION_M5_INCOMPLETE"
                if l1_source_timeframe == "M5"
                else "ASIAN_SESSION_MISSING_BARS"
            )
            missing_required_windows.append(
                {
                    "layer": "L1",
                    "window": (
                        f"Asian M5 session {session_date.isoformat()}"
                        if l1_source_timeframe == "M5"
                        else f"Asian session {session_date.isoformat()}"
                    ),
                    "missing_slots": l1_completeness["missing_slots"],
                    "missing_slot_samples": l1_completeness["missing_slot_samples"],
                    "source_timeframe": l1_source_timeframe,
                }
            )
        elif not relative_lookback_complete:
            l1_status = "INCOMPLETE"
            l1_reason = "ASIAN_RELATIVE_LOOKBACK_INCOMPLETE"
        else:
            l1_status = "LOCKED"
            l1_reason = None

        if not relative_lookback_complete:
            missing_required_windows.append(
                {
                    "layer": "L1",
                    "window": "20-session Asian relative lookback",
                    "sessions_present": len(recent_asian),
                    "required_sessions": L1_REL_LOOKBACK,
                    "complete_sessions": len(complete_ranges),
                    "missing_session_samples": missing_asian_sessions[:8],
                }
            )

        # Defect A: keep the H1 structural pattern separate from the M5
        # confirmation requirement, observed evidence and entry eligibility.
        l1_structural_rekey = bool(l1_complete and "REKEY" in setup)
        required_confirmation_tf = (
            "M5"
            if action == "M5 RE-ENTRY" or "REKEY" in setup
            else ("H1" if l1_complete else None)
        )
        m5_observations_after_pattern = [
            b for b in m5_bars if b.open_time >= last.close_time
        ]
        if required_confirmation_tf == "M5":
            confirmation_status = "NOT_OBSERVED"
            confirmation_observed = False
            confirmation_reason = (
                "M5_CONFIRMATION_PREDICATE_UNSPECIFIED_IN_FROZEN_SOURCE_NOT_CONFIRMED"
                if m5_bars
                else "NO_VERIFIED_M5_OBSERVATIONS_FOR_CUTOFF"
            )
        elif required_confirmation_tf == "H1" and l1_status == "LOCKED":
            confirmation_status = "OBSERVED"
            confirmation_observed = True
            confirmation_reason = "H1_STRUCTURAL_INTERFACE_ONLY_NOT_A_TRADE_INSTRUCTION"
        else:
            confirmation_status = "NOT_OBSERVED"
            confirmation_observed = False
            confirmation_reason = "L1_NOT_LOCKED"
        if required_confirmation_tf == "M5":
            entry_eligibility = "NOT_ELIGIBLE"
            entry_eligibility_reason = "M5_CONFIRMATION_REQUIRED_NOT_OBSERVED"
        elif l1_status == "LOCKED":
            entry_eligibility = "NOT_ELIGIBLE"
            entry_eligibility_reason = "FROZEN_INTERFACE_NOT_TRADE_INSTRUCTION"
        else:
            entry_eligibility = "NOT_ELIGIBLE"
            entry_eligibility_reason = "L1_NOT_LOCKED"
        l1_concepts = {
            "structural_setup_recognition": {
                "recognized": bool(l1_complete and setup not in ("WAIT FOR ASIAN LOCK", "INCOMPLETE DATA — WAIT FOR COMPLETE ASIAN SESSION")),
                "setup": setup,
                "action": action,
                "pattern_candle": {
                    "open_time": _iso(last.open_time),
                    "close_time": _iso(last.close_time),
                    "open": _fmt(last.open),
                    "high": _fmt(last.high),
                    "low": _fmt(last.low),
                    "close": _fmt(last.close),
                },
            },
            "structural_rekey_status": (
                "STRUCTURAL_CONFIRMED"
                if l1_structural_rekey
                else ("NOT_ACTIVE" if l1_complete else "INCOMPLETE")
            ),
            "required_confirmation_timeframe": required_confirmation_tf,
            "observed_confirmation_evidence": {
                "status": confirmation_status,
                "observed": confirmation_observed,
                "reason": confirmation_reason,
                "required_timeframe": required_confirmation_tf,
                "rule_status": (
                    "M5_REENTRY_PREDICATE_UNSPECIFIED_IN_FROZEN_SOURCE"
                    if required_confirmation_tf == "M5"
                    else "H1_CLOSE_PATTERN"
                ),
                "rule_note": (
                    "Frozen Pine names 'M5 RE-ENTRY' but gives no numerical M5 confirmation predicate; H1 structure is never treated as M5 confirmation."
                    if required_confirmation_tf == "M5"
                    else "H1 structural evaluation only; never a trade instruction."
                ),
                "m5_available": bool(m5_bars),
                "m5_observations_after_pattern": len(m5_observations_after_pattern),
                "latest_completed_m5_before_cutoff": m5_bar_payload(m5_bars[-1] if m5_bars else None),
            },
            "entry_eligibility": entry_eligibility,
            "entry_eligibility_reason": entry_eligibility_reason,
            "invalidation": {
                "price": _fmt(invalidation),
                "status": "DEFINED" if invalidation is not None else "NONE",
                "timeframe": required_confirmation_tf,
            },
        }
        l1 = {
            "status": l1_status,
            "reason": l1_reason,
            "session_date": session_date.isoformat(),
            "locked_session_date": session_date.isoformat(),
            "asian_range": {
                "high": _fmt(ar_hi),
                "low": _fmt(ar_lo),
                "mid": _fmt(ar_mid),
                "size": _fmt(ar),
            },
            "completeness": l1_completeness,
            "complete": l1_complete,
            "tier": (f"L1-T{l1_tier}" if l1_tier else "NO-GO") if l1_complete else None,
            "tier_thresholds": {
                "T1_max": str(L1_T1_MAX),
                "T2_max": str(L1_T2_MAX),
                "T3_max": str(L1_T3_MAX),
            },
            "relative_state": relative_state,
            "relative_ratio": _fmt(ar_relative) if ar_relative is not None else None,
            "relative_lookback_median": _fmt(ar_normal),
            "relative_lookback_required": L1_REL_LOOKBACK,
            "relative_lookback_sessions": len(recent_asian),
            "relative_lookback_complete": relative_lookback_complete,
            "relative_lookback_status": (
                "LOCKED" if relative_lookback_complete else ("INCOMPLETE" if recent_asian else "BUILDING")
            ),
            "extensions": {
                "up_32": _fmt(ar_up132),
                "up_68": _fmt(ar_up168),
                "down_32": _fmt(ar_dn132),
                "down_68": _fmt(ar_dn168),
            },
            "setup": setup,
            "action": action,
            "target": _fmt(target),
            "invalidation": _fmt(invalidation),
            "m5_required_for_action": action == "M5 RE-ENTRY",
            "source_timeframe": l1_source_timeframe,
            "final_m5_candle": (
                asian_display.get("final_candle")
                if l1_source_timeframe == "M5" and asian_display is not None
                else None
            ),
            "m5_refinement": {
                "available": bool(m5_bars) and l1_source_timeframe == "M5",
                "source_timeframe": l1_source_timeframe,
                "asian_session_window": "19:00-03:00 America/New_York",
                "final_candle_expected_open": (
                    asian_display.get("final_candle_expected_open")
                    if l1_source_timeframe == "M5" and asian_display is not None
                    else None
                ),
                "final_candle_expected_open_ny": (
                    asian_display.get("final_candle_expected_open_ny")
                    if l1_source_timeframe == "M5" and asian_display is not None
                    else None
                ),
                "final_candle_present": bool(
                    l1_source_timeframe == "M5"
                    and asian_display is not None
                    and asian_display.get("final_candle_present")
                ),
                "session_expected_slots": l1_completeness["expected_slots"],
                "session_present_slots": l1_completeness["present_slots"],
            },
            "concepts": l1_concepts,
            "building_session": (
                {
                    "session_date": building_asian["session_date"].isoformat(),
                    "high": _fmt(building_asian["high"]),
                    "low": _fmt(building_asian["low"]),
                    "size": _fmt(building_asian["size"]),
                    "observed_slots": building_asian["observed_slots"],
                    "expected_slots": building_asian["expected_slots"],
                    "provisional": True,
                }
                if building_asian is not None
                else None
            ),
            "research_status": "FROZEN_INTERFACE_TIERS / thresholds from Pine source; not a trade signal",
        }
        if not relative_lookback_complete:
            l1["relative_lookback_missing_sessions"] = max(
                0, L1_REL_LOOKBACK - len(recent_asian)
            )
    else:
        l1 = {
            "status": "BUILDING" if building_asian is not None else "UNAVAILABLE",
            "reason": "NO_LOCKED_ASIAN_SESSION_IN_WINDOW",
            "session_date": (
                building_asian["session_date"].isoformat() if building_asian else None
            ),
            "locked_session_date": None,
            "asian_range": None,
            "complete": False,
            "tier": None,
            "tier_thresholds": {
                "T1_max": str(L1_T1_MAX),
                "T2_max": str(L1_T2_MAX),
                "T3_max": str(L1_T3_MAX),
            },
            "relative_state": "BUILDING" if building_asian is not None else "UNAVAILABLE",
            "relative_lookback_required": L1_REL_LOOKBACK,
            "relative_lookback_sessions": 0,
            "relative_lookback_complete": False,
            "building_session": (
                {
                    "session_date": building_asian["session_date"].isoformat(),
                    "high": _fmt(building_asian["high"]),
                    "low": _fmt(building_asian["low"]),
                    "size": _fmt(building_asian["size"]),
                    "observed_slots": building_asian["observed_slots"],
                    "expected_slots": building_asian["expected_slots"],
                    "provisional": True,
                }
                if building_asian is not None
                else None
            ),
            "setup": "WAIT FOR ASIAN LOCK",
            "action": "WAIT",
            "source_timeframe": l1_source_timeframe,
            "final_m5_candle": None,
            "m5_refinement": {
                "available": bool(m5_bars) and l1_source_timeframe == "M5",
                "source_timeframe": l1_source_timeframe,
                "final_candle_expected_open": None,
                "final_candle_expected_open_ny": None,
                "final_candle_present": False,
            },
            "concepts": {
                "structural_setup_recognition": {
                    "recognized": False,
                    "setup": "WAIT FOR ASIAN LOCK",
                    "action": "WAIT",
                    "pattern_candle": None,
                },
                "structural_rekey_status": "NOT_ACTIVE" if l1_source_timeframe else "INCOMPLETE",
                "required_confirmation_timeframe": None,
                "observed_confirmation_evidence": {
                    "status": "NOT_OBSERVED",
                    "observed": False,
                    "reason": "NO_LOCKED_ASIAN_SESSION",
                    "required_timeframe": None,
                    "rule_status": "NOT_APPLICABLE",
                    "m5_available": bool(m5_bars),
                    "m5_observations_after_pattern": 0,
                    "latest_completed_m5_before_cutoff": m5_bar_payload(m5_bars[-1] if m5_bars else None),
                },
                "entry_eligibility": "NOT_ELIGIBLE",
                "entry_eligibility_reason": "NO_LOCKED_ASIAN_SESSION",
                "invalidation": {"price": None, "status": "NONE", "timeframe": None},
            },
            "research_status": "FROZEN_INTERFACE_TIERS",
        }

    # ------------------------------------------------------------------ L2
    assert current_week_key is not None
    cur_week_key = current_week_key
    cur_week = weeks[cur_week_key]
    last_in_mr = bool(cur_week["bars"]) and in_monday_range(
        cur_week["bars"][-1].open_time
    )

    def expected_week_slots(week_key: date) -> tuple[datetime, ...]:
        start = datetime.combine(week_key - timedelta(days=1), time(17, 0), tzinfo=NY)
        end = datetime.combine(week_key + timedelta(days=5), time(0, 0), tzinfo=NY)
        return expected_h1_slots_ny(start, end)

    def week_mr_record(week_key: date, is_current: bool) -> dict[str, Any]:
        entry = weeks[week_key]
        expected = expected_monday_range_slots(week_key)
        present_mr = {bar.open_time for bar in entry["bars"] if in_monday_range(bar.open_time)}
        comp = _completeness(expected, present_mr)
        if entry["mr_started"] and entry["mr_work_hi"] is not None:
            mr_hi = entry["mr_work_hi"]
            mr_lo = entry["mr_work_lo"]
            mr_size = mr_hi - mr_lo
            mr_mid = (mr_hi + mr_lo) / Decimal(2)
        else:
            mr_hi = mr_lo = mr_size = mr_mid = None
        mr_end_due = (max(expected) + H1_DELTA) if expected else None
        mr_finished_by_cutoff = bool(
            entry["mr_ended"]
            or (is_current and mr_end_due is not None and cutoff_dt >= mr_end_due)
        )
        if mr_finished_by_cutoff:
            if entry["mr_started"] and comp["complete"]:
                status = "LOCKED"
                locked = True
            else:
                status = "INCOMPLETE"
                locked = False
        elif is_current and last_in_mr:
            status = "BUILDING"
            locked = False
        else:
            status = "INCOMPLETE"
            locked = False
        final_open = max(expected) if expected else None
        final_bar = next(
            (bar for bar in entry["bars"] if final_open is not None and bar.open_time == final_open),
            None,
        )
        return {
            "week_key": week_key,
            "status": status,
            "locked": locked,
            "high": mr_hi,
            "low": mr_lo,
            "size": mr_size,
            "mid": mr_mid,
            "completeness": comp,
            "observed_mr_slots": len(present_mr),
            "expected_mr_slots": len(expected),
            "final_expected_open": final_open,
            "final_candle": (
                {
                    "open_time": _iso(final_bar.open_time),
                    "close_time": _iso(final_bar.close_time),
                    "open_time_ny": final_bar.open_time.astimezone(NY).isoformat(),
                    "open": _fmt(final_bar.open),
                    "high": _fmt(final_bar.high),
                    "low": _fmt(final_bar.low),
                    "close": _fmt(final_bar.close),
                }
                if final_bar is not None
                else None
            ),
        }

    current_mr = week_mr_record(cur_week_key, True)

    # Completeness of the immediately preceding 26 calendar weeks for the
    # normal median.  A missing/incomplete intervening week cannot be skipped
    # by substituting an older week from before a coverage gap.
    required_week_keys = [
        cur_week_key - timedelta(days=7 * offset)
        for offset in range(L2_NORMAL_LOOKBACK, 0, -1)
    ]
    recent_week_ranges: list[Decimal] = []
    prior_considered = 0
    missing_week_samples: list[str] = []
    for w_key in required_week_keys:
        entry = weeks.get(w_key)
        if entry is None:
            missing_week_samples.append(w_key.isoformat())
            continue
        prior_considered += 1
        exp_week = expected_week_slots(w_key)
        comp_week = _completeness(exp_week, [b.open_time for b in entry["bars"]])
        if comp_week["complete"] and entry["week_hi"] is not None and entry["week_lo"] is not None:
            if entry["week_hi"] > entry["week_lo"]:
                recent_week_ranges.append(entry["week_hi"] - entry["week_lo"])
                continue
        missing_week_samples.append(w_key.isoformat())
    normal_week = _median(recent_week_ranges)
    normal_lookback_complete = (
        len(required_week_keys) == L2_NORMAL_LOOKBACK
        and len(recent_week_ranges) == L2_NORMAL_LOOKBACK
    )

    printed_week = cur_week["week_hi"] - cur_week["week_lo"]
    weekly_consumption = (
        printed_week / normal_week
        if normal_week and normal_week > 0 and normal_lookback_complete
        else None
    )
    if not normal_lookback_complete:
        weekly_pace = "INCOMPLETE"
    elif weekly_consumption is None:
        weekly_pace = "BUILDING"
    elif weekly_consumption < L2_UNDER_MAX:
        weekly_pace = "UNDER"
    elif weekly_consumption <= L2_NORMAL_MAX:
        weekly_pace = "NORMAL"
    else:
        weekly_pace = "OVER"
    if cur_week["week_hi"] > cur_week["week_lo"]:
        week_location = (last.close - cur_week["week_lo"]) / (
            cur_week["week_hi"] - cur_week["week_lo"]
        )
    else:
        week_location = None
    if week_location is None:
        week_location_state = "—"
    elif week_location < Decimal(1) / Decimal(3):
        week_location_state = "LOWER THIRD"
    elif week_location > Decimal(2) / Decimal(3):
        week_location_state = "UPPER THIRD"
    else:
        week_location_state = "MIDDLE THIRD"

    mr_hi = current_mr["high"]
    mr_lo = current_mr["low"]
    mr_size = current_mr["size"]
    mr_mid = current_mr["mid"]
    mr_usable = current_mr["status"] == "LOCKED"
    l2_tier = 0
    if mr_usable and mr_size is not None:
        l2_tier = 1 if mr_size <= L2_T1_MAX else 2 if mr_size <= L2_T2_MAX else 3

    mr_up025 = mr_up050 = mr_up100 = mr_dn025 = mr_dn050 = mr_dn100 = None
    if mr_usable and mr_size is not None and mr_lo is not None and mr_hi is not None:
        mr_up025 = mr_hi + mr_size * Decimal("0.25")
        mr_up050 = mr_hi + mr_size * Decimal("0.50")
        mr_up100 = mr_hi + mr_size
        mr_dn025 = mr_lo - mr_size * Decimal("0.25")
        mr_dn050 = mr_lo - mr_size * Decimal("0.50")
        mr_dn100 = mr_lo - mr_size

    # Weekly OCC / opposite sweep accounting after the MR lock.
    weekly_occ = False
    weekly_dir = 0
    weekly_opp_sweep = False
    if mr_usable:
        for bar in cur_week["bars"]:
            ny = bar.open_time.astimezone(NY)
            if ny.weekday() > 4 or mr_hi is None or mr_lo is None:
                continue
            if not weekly_occ:
                if bar.close > mr_hi:
                    weekly_occ, weekly_dir = True, 1
                elif bar.close < mr_lo:
                    weekly_occ, weekly_dir = True, -1
                else:
                    if bar.high > mr_hi and bar.close <= mr_hi:
                        weekly_opp_sweep = True
                    if bar.low < mr_lo and bar.close >= mr_lo:
                        weekly_opp_sweep = True

    tue_pace_locked: str | None = None
    tue_location_locked: str | None = None
    tue_path_dir = 0
    tue_locked = False
    tue_range_left_ref: Decimal | None = None
    tue_status = "BUILDING"
    tue_completeness: dict[str, Any] | None = None
    if mr_usable:
        tue_week_hi: Decimal | None = None
        tue_week_lo: Decimal | None = None
        present_so_far: set[datetime] = set()
        for bar in cur_week["bars"]:
            present_so_far.add(bar.open_time)
            ny = bar.open_time.astimezone(NY)
            tue_week_hi = bar.high if tue_week_hi is None else max(tue_week_hi, bar.high)
            tue_week_lo = bar.low if tue_week_lo is None else min(tue_week_lo, bar.low)
            if ny.weekday() == 1 and ny.hour >= 15 and not tue_locked:
                start_week = datetime.combine(
                    cur_week_key - timedelta(days=1), time(17, 0), tzinfo=NY
                )
                expected_through = expected_h1_slots_ny(
                    start_week, (bar.open_time + H1_DELTA).astimezone(NY)
                )
                tue_completeness = _completeness(expected_through, present_so_far)
                if not tue_completeness["complete"]:
                    tue_status = "INCOMPLETE"
                    break
                printed = tue_week_hi - tue_week_lo
                consumption = printed / normal_week if normal_week and normal_week > 0 else None
                if not normal_lookback_complete:
                    pace = "INCOMPLETE"
                elif consumption is None:
                    pace = "BUILDING"
                elif consumption < L2_UNDER_MAX:
                    pace = "UNDER"
                elif consumption <= L2_NORMAL_MAX:
                    pace = "NORMAL"
                else:
                    pace = "OVER"
                loc = (bar.close - tue_week_lo) / printed if printed > 0 else None
                if loc is None:
                    loc_state = "—"
                elif loc < Decimal(1) / Decimal(3):
                    loc_state = "LOWER THIRD"
                elif loc > Decimal(2) / Decimal(3):
                    loc_state = "UPPER THIRD"
                else:
                    loc_state = "MIDDLE THIRD"
                tue_pace_locked = pace
                tue_location_locked = loc_state
                non_over = pace in ("UNDER", "NORMAL")
                tue_path_dir = (
                    1
                    if non_over and loc_state == "UPPER THIRD"
                    else -1
                    if non_over and loc_state == "LOWER THIRD"
                    else 0
                )
                tue_range_left_ref = (
                    max(normal_week - printed, Decimal(0)) if normal_week else None
                )
                tue_locked = True
                tue_status = "LOCKED"
                break
        if not tue_locked and tue_status != "INCOMPLETE":
            # Was the Tuesday 15:00 checkpoint due before the cutoff?
            tue_ref = datetime.combine(
                cur_week_key + timedelta(days=1), time(15, 0), tzinfo=NY
            )
            expected_cp = [
                slot
                for slot in expected_week_slots(cur_week_key)
                if slot >= tue_ref.astimezone(UTC)
            ]
            if expected_cp and cutoff_dt >= expected_cp[0].astimezone(UTC) + H1_DELTA:
                tue_status = "INCOMPLETE"
                tue_completeness = {
                    "expected_slots": None,
                    "present_slots": None,
                    "missing_slots": None,
                    "complete": False,
                    "reason": "TUESDAY_CHECKPOINT_MISSING_BARS",
                    "missing_slot_samples": [],
                }
            else:
                tue_status = "BUILDING"
    else:
        tue_status = current_mr["status"] if current_mr["status"] != "LOCKED" else "INCOMPLETE"

    # A stale cutoff in a new week without observations must not present the
    # previous week's tier as the current weekly state.
    stale_week = stale and cutoff_ny.date() is not None and monday_range_week_key(cutoff_dt) != cur_week_key
    if stale_week and mr_usable:
        mr_usable = False
        l2_tier = 0
        mr_up025 = mr_up050 = mr_up100 = mr_dn025 = mr_dn050 = mr_dn100 = None
        weekly_occ = False
        weekly_dir = 0
        weekly_opp_sweep = False
        tue_locked = False
        tue_path_dir = 0
        tue_status = "STALE"

    tue_path_locked = tue_locked
    legacy_weekly = (
        "STALE — NO CURRENT WEEK DATA"
        if stale_week
        else "INCOMPLETE DATA — NO LOCKED MORNING RANGE"
        if current_mr["status"] == "INCOMPLETE"
        else "WAITING FOR MR"
        if current_mr["status"] == "BUILDING"
        else (
            ("DEEP RESET" if weekly_opp_sweep else "COILED SPRING")
            if l2_tier == 1
            else (
                ("STANDARD REKEY" if weekly_opp_sweep else "STANDARD BREATH")
                if l2_tier == 2
                else "W-T3 HIGH CONSUMPTION"
            )
        )
    )
    l2_setup = (
        "TUE DIRECTIONAL-THIRD CONTINUATION" if tue_path_dir != 0 else legacy_weekly
    )
    l2_direction = (
        "LONG PATH"
        if tue_path_dir == 1
        else "SHORT PATH"
        if tue_path_dir == -1
        else "LONG OCC"
        if weekly_dir == 1
        else "SHORT OCC"
        if weekly_dir == -1
        else "WAIT"
    )
    l2_delivery = (
        "THU-FRI / FRI BIAS"
        if tue_pace_locked == "UNDER"
        else "WED-FRI"
        if tue_pace_locked == "NORMAL"
        else "STATE-DEPENDENT"
        if tue_pace_locked == "OVER"
        else "WAIT"
    )
    l2_target = (
        "NEW WEEK HIGH → L1 EXECUTION"
        if tue_path_dir == 1
        else "NEW WEEK LOW → L1 EXECUTION"
        if tue_path_dir == -1
        else "+0.50 MR / +1.00 RUNNER"
        if l2_tier == 1
        else "+0.25 MR / +0.50 RUNNER"
        if l2_tier == 2
        else "NO CHASE — REQUIRE L1"
        if l2_tier == 3
        else "—"
    )
    l2_action = (
        "WAIT FOR L1 ENTRY IN PATH DIRECTION"
        if tue_path_dir != 0
        else "STATE ACTIVE — EXECUTE WITH L1"
        if weekly_occ
        else "WAIT FOR OCC / TUE PATH LOCK"
        if mr_usable
        else "WAIT FOR COMPLETE MONDAY RANGE DATA"
    )

    if mr_usable:
        add_level("L2.MR_HIGH", "L2", "Monday Range High", mr_hi, "range")
        add_level("L2.MR_MID", "L2", "Monday Range Mid", mr_mid, "pivot")
        add_level("L2.MR_LOW", "L2", "Monday Range Low", mr_lo, "range")
        add_level("L2.MR_UP025", "L2", "+0.25 MR", mr_up025, "target")
        add_level("L2.MR_UP050", "L2", "+0.50 MR", mr_up050, "target")
        add_level("L2.MR_DN025", "L2", "-0.25 MR", mr_dn025, "target")
        add_level("L2.MR_DN050", "L2", "-0.50 MR", mr_dn050, "target")

    if current_mr["status"] == "INCOMPLETE":
        missing_required_windows.append(
            {
                "layer": "L2",
                "window": f"Monday Range week {cur_week_key.isoformat()}",
                "missing_slots": current_mr["completeness"]["missing_slots"],
                "missing_slot_samples": current_mr["completeness"]["missing_slot_samples"],
            }
        )
    if not normal_lookback_complete:
        missing_required_windows.append(
            {
                "layer": "L2",
                "window": "26 completed weekly ranges",
                "complete_weeks": len(recent_week_ranges),
                "required_weeks": L2_NORMAL_LOOKBACK,
                "prior_weeks_present": prior_considered,
                "missing_week_samples": missing_week_samples[:8],
            }
        )

    if stale_week:
        l2_status = "STALE"
        l2_reason = "NO_BARS_IN_CURRENT_WEEK_FOR_CUTOFF"
    elif not normal_lookback_complete:
        l2_status = "INCOMPLETE"
        l2_reason = "WEEKLY_LOOKBACK_INCOMPLETE"
    elif current_mr["status"] == "BUILDING":
        l2_status = "BUILDING"
        l2_reason = "MONDAY_RANGE_IN_PROGRESS"
    elif current_mr["status"] == "LOCKED":
        l2_status = "LOCKED"
        l2_reason = None
    else:
        l2_status = "INCOMPLETE"
        l2_reason = "MONDAY_RANGE_MISSING_BARS"

    mr_output = {
        "canonical_name": "Monday Range",
        "window": "Sunday 17:00 → Monday 17:00 America/New_York",
        "status": "STALE" if stale_week else current_mr["status"],
        "week_key": cur_week_key.isoformat(),
        "high": _fmt(mr_hi) if current_mr["high"] is not None else None,
        "low": _fmt(mr_lo) if current_mr["low"] is not None else None,
        "mid": _fmt(mr_mid) if current_mr["mid"] is not None else None,
        "size": _fmt(mr_size) if current_mr["size"] is not None else None,
        "locked": current_mr["status"] == "LOCKED" and not stale_week,
        "tier": f"W-T{l2_tier}" if l2_tier else None,
        "completeness": current_mr["completeness"],
        "observed_mr_slots": current_mr["observed_mr_slots"],
        "expected_mr_slots": current_mr["expected_mr_slots"],
        "final_expected_open": _iso(current_mr["final_expected_open"]) if current_mr["final_expected_open"] else None,
        "final_expected_open_ny": current_mr["final_expected_open"].astimezone(NY).strftime("%H:%M") if current_mr["final_expected_open"] else None,
        "final_candle": current_mr["final_candle"],
        "established_by": {
            "rule": "lock on completed H1 candle closing at Monday 17:00 America/New_York",
            "final_candle": current_mr["final_candle"],
        },
    }
    l2 = {
        "status": l2_status,
        "reason": l2_reason,
        "week_start": cur_week_key.isoformat(),
        "monday_range": mr_output,
        "monday_london_range": {
            "status": "UNAVAILABLE",
            "reason": "CANONICAL_GAP_LONDON_MLR",
            "note": "Monday London Range has no canonical bounds (GAP-2); Monday Range is not substituted for it.",
        },
        "tier": f"W-T{l2_tier}" if l2_tier else None,
        "tier_thresholds": {"T1_max": str(L2_T1_MAX), "T2_max": str(L2_T2_MAX)},
        "normal_week_median": _fmt(normal_week),
        "normal_week_lookback_weeks": len(recent_week_ranges),
        "normal_week_lookback_required": L2_NORMAL_LOOKBACK,
        "normal_week_lookback_complete": normal_lookback_complete,
        "printed_week_range": _fmt(printed_week),
        "weekly_consumption": _fmt(weekly_consumption) if weekly_consumption is not None else None,
        "weekly_pace": weekly_pace,
        "week_location": _fmt(week_location) if week_location is not None else None,
        "week_location_state": week_location_state,
        "weekly_occ": weekly_occ,
        "weekly_direction": l2_direction,
        "weekly_opposite_sweep": weekly_opp_sweep,
        "legacy_weekly_state": legacy_weekly,
        "tuesday_path": {
            "checkpoint": "Tuesday 15:00 NY",
            "status": tue_status,
            "locked": tue_path_locked,
            "pace_at_lock": tue_pace_locked,
            "location_at_lock": tue_location_locked,
            "direction": "LONG PATH" if tue_path_dir == 1 else "SHORT PATH" if tue_path_dir == -1 else "NONE",
            "range_left_reference": _fmt(tue_range_left_ref) if tue_range_left_ref is not None else None,
            "completeness": tue_completeness,
        },
        "delivery_context": l2_delivery,
        "setup": l2_setup,
        "target": l2_target,
        "action": l2_action,
        "targets": {
            "up_025": _fmt(mr_up025),
            "up_050": _fmt(mr_up050),
            "up_100": _fmt(mr_up100),
            "dn_025": _fmt(mr_dn025),
            "dn_050": _fmt(mr_dn050),
            "dn_100": _fmt(mr_dn100),
        },
        "research_status": "FROZEN_WEEKLY_ARCHITECTURE / Tuesday path state promoted; state is not a blind entry",
        "research_note": "Tuesday 12:00-18:00 NY is the primary Gold weekly decision window; L2 hands execution to L1.",
    }

    # ------------------------------------------------------------------ L3
    q_year, q_num = quarter_key  # type: ignore[misc]
    quarter_days = expected_trading_days(q_year, (q_num - 1) * 3 + 1)
    m1_month = (q_num - 1) * 3 + 1
    seed_expected = expected_quarter_seed_slots(q_year, q_num)
    seed_final = _completeness(seed_expected, present_all)

    def _first_day_slot_close(year: int, month: int, day_index: int) -> datetime | None:
        try:
            month_start = date(year, month, 1)
        except ValueError:
            return None
        days = expected_trading_days(year, month)
        if len(days) <= day_index:
            return None
        slots = expected_h1_slots_for_local_date(days[day_index])
        return slots[0] + H1_DELTA if slots else None

    d4_lock_due = _first_day_slot_close(q_year, m1_month, 3)
    d12_lock_due = _first_day_slot_close(q_year, m1_month, 11)
    m2_month = m1_month + 1
    m2_year = q_year + (1 if m2_month > 12 else 0)
    m2_month = 1 if m2_month > 12 else m2_month
    m2_lock_due = _first_day_slot_close(m2_year, m2_month, 0)

    if seed_locked and seed_complete_at_lock:
        seed_status = "LOCKED"
    elif seed_locked and not seed_complete_at_lock:
        seed_status = "INCOMPLETE"
    elif d4_lock_due is not None and cutoff_dt >= d4_lock_due:
        seed_status = "INCOMPLETE"
    else:
        seed_status = "BUILDING"
    seed_complete = bool(seed_locked and seed_complete_at_lock and seed_final["complete"])
    if seed_status == "INCOMPLETE":
        missing_required_windows.append(
            {
                "layer": "L3",
                "window": "D1-D3 seed",
                "completeness": seed_final,
            }
        )

    prior_expected = expected_quarter_prior_slots(q_year, q_num)
    prior_final = _completeness(prior_expected, present_all)
    if quarter_prior_locked and quarter_prior_complete_at_lock:
        prior_status = "LOCKED"
    elif quarter_prior_locked and not quarter_prior_complete_at_lock:
        prior_status = "INCOMPLETE"
    elif d12_lock_due is not None and cutoff_dt >= d12_lock_due:
        prior_status = "INCOMPLETE"
    else:
        prior_status = "BUILDING"
    prior_complete = bool(quarter_prior_locked and quarter_prior_complete_at_lock and prior_final["complete"])
    if prior_status == "INCOMPLETE":
        missing_required_windows.append(
            {
                "layer": "L3",
                "window": "D1-D11 quarter prior",
                "completeness": prior_final,
            }
        )

    m1_expected = expected_month_slots(q_year, m1_month)
    m1_final = _completeness(m1_expected, present_all)
    if m1_locked and m1_complete_at_lock:
        m1_status = "LOCKED"
    elif m1_locked and not m1_complete_at_lock:
        m1_status = "INCOMPLETE"
    elif m2_lock_due is not None and cutoff_dt >= m2_lock_due:
        m1_status = "INCOMPLETE"
    else:
        m1_status = "BUILDING"
    m1_complete = bool(m1_locked and m1_complete_at_lock and m1_final["complete"])
    if m1_status == "INCOMPLETE":
        missing_required_windows.append(
            {
                "layer": "L3",
                "window": f"Full M1 month {q_year}-{m1_month:02d}",
                "completeness": m1_final,
            }
        )

    seed_dir_edge = (
        (seed_high if seed_dir == 1 else seed_low) if seed_locked else None
    )
    seed_opp_edge = (
        (seed_low if seed_dir == 1 else seed_high) if seed_locked else None
    )
    seed25 = seed50 = seed68 = seed_x25 = seed_x50 = None
    if seed_locked and seed_range is not None and seed_dir_edge is not None:
        seed25 = seed_dir_edge - Decimal(seed_dir) * seed_range * Decimal("0.25")
        seed50 = seed_dir_edge - Decimal(seed_dir) * seed_range * Decimal("0.50")
        seed68 = seed_dir_edge - Decimal(seed_dir) * seed_range * Decimal("0.68")
        seed_x25 = seed_dir_edge + Decimal(seed_dir) * seed_range * Decimal("0.25")
        seed_x50 = seed_dir_edge + Decimal(seed_dir) * seed_range * Decimal("0.50")

    m1_edge = (m1_high if m1_dir == 1 else m1_low) if m1_locked else None
    m1_opp_edge = (m1_low if m1_dir == 1 else m1_high) if m1_locked else None
    m1_levels: dict[str, Decimal | None] = {}
    if m1_complete and m1_range is not None and m1_edge is not None:
        for pct in ("25", "50", "68", "80", "100", "110", "120", "132", "168"):
            m1_levels[pct] = _level_pct(m1_edge, m1_range, m1_dir, pct)
        for mult in ("25", "50", "85"):
            m1_levels[f"-{mult}"] = _level_ext(
                m1_edge, m1_range, m1_dir, f"0.{mult}"
            )
    else:
        m1_levels = {}

    state_68_80 = bool(m1_complete and acc["68"] >= 8 and acc["80"] < 8)
    state_80_100 = bool(m1_complete and acc["80"] >= 8 and acc["100"] < 8)
    state_80_100_strong = bool(m1_complete and acc["80"] >= 24 and acc["100"] < 8)
    state_120_132 = bool(m1_complete and acc["120"] >= 8 and acc["132"] < 8)
    state_132_decision = bool(m1_complete and acc["132"] >= 8)

    current_month_pos = ((last_ny.month - 1) % 3) + 1
    close_now = last.close
    in_m2_reload = bool(
        m1_complete
        and current_month_pos == 2
        and m1_levels.get("25") is not None
        and m1_levels.get("50") is not None
        and min(m1_levels["25"], m1_levels["50"])
        <= close_now
        <= max(m1_levels["25"], m1_levels["50"])
    )

    l3_setup = "BUILDING QUARTER"
    l3_status_label = "WAIT"
    l3_entry = "—"
    l3_invalid: Decimal | None = None
    l3_target_text = "—"
    l3_benchmark = "—"
    active_setup = "NONE"
    entry_rule = ""

    # Required-window gating: no promoted setup or level is actionable when
    # its prerequisite historical window is incomplete.
    quarter_gate_incomplete = (
        seed_status == "INCOMPLETE"
        or prior_status == "INCOMPLETE"
        or m1_status == "INCOMPLETE"
    )
    if quarter_gate_incomplete:
        active_setup = "INCOMPLETE DATA"
        l3_setup = "INCOMPLETE DATA"
        l3_status_label = "WAIT FOR COMPLETE REQUIRED WINDOWS"
        l3_entry = "NO SIGNAL"
        entry_rule = "Required L3 historical window has missing bars; no setup state or level is promoted."
    elif current_month_pos == 1:
        if not seed_complete:
            active_setup = "BUILDING QUARTER"
            entry_rule = "Seed window is still building; wait for D1-D3 completion."
        elif seed_reload_triggered:
            active_setup = "M1 SEED RELOAD"
            l3_status_label = "ACTIVE"
            l3_entry = "RECOVERY THROUGH SEED 25"
            l3_invalid = seed68
            l3_target_text = _fmt(seed_dir_edge) or "—"
            l3_benchmark = "EDGE 83.6% | N55"
            entry_rule = (
                "Sequence: D1-D3 directional break, revisit of the 25-50% reload region, "
                "H1 recovery through the 25% node in the original seed direction. "
                "Invalidation 68%. Target: return to the D1-D3 directional edge. "
                "Do not blind-limit the 25-50 zone; recovery is required."
            )
        elif seed_break_triggered:
            active_setup = "M1 SEED BREAK"
            l3_status_label = "ACTIVE"
            l3_entry = "H1 BEYOND SEED EDGE"
            l3_invalid = seed50
            l3_target_text = _fmt(seed_x25) or "—"
            l3_benchmark = "+0.25 = 80.3% | N76"
            entry_rule = (
                "Trigger: first H1 close beyond the D1-D3 directional edge. "
                "Primary invalidation: D1-D3 50% rekey. Primary target: +0.25x D1-D3. "
                "Research result 61/76 = 80.3% target-before-stop; runner +0.50x = 61.8% overall."
            )
        elif quarter_prior_locked and quarter_prior_complete_at_lock:
            active_setup = "D2-D11 QUARTER PRIOR"
            l3_status_label = "BULL" if quarter_prior_dir == 1 else "BEAR"
            l3_entry = "CONTEXT ONLY"
            l3_target_text = "QUARTER DIRECTION PRIOR"
            l3_benchmark = "71.4% | N84"
            entry_rule = "D2 open to D11 close is a prior, not a deterministic destination law."
        elif seed_complete:
            active_setup = "D1-D3 M1 PATH SEED"
            l3_status_label = "BULL" if seed_dir == 1 else "BEAR"
            l3_entry = "WAIT FOR SEED BREAK"
            l3_benchmark = "PATH / FIRST-BREAK STATE"
    elif m1_complete:
        if state_132_decision:
            active_setup = "132 DEEP DECISION"
            l3_status_label = "NO AUTO 168"
            l3_entry = "CONTEXT / WAIT"
            l3_invalid = m1_levels.get("120")
            l3_target_text = "168 NOT PROMOTED"
            l3_benchmark = "132→168 PARKED"
            entry_rule = "132 is a deep decision state; 168 requires additional evidence or context."
        elif state_120_132:
            active_setup = "120+8H → 132"
            l3_status_label = "PRIMARY"
            l3_entry = "120 ACCEPTED 8H"
            l3_invalid = m1_levels.get("100")
            l3_target_text = _fmt(m1_levels.get("132")) or "—"
            l3_benchmark = "96.0% | N25"
            entry_rule = "120 + 8h -> 132: 24/25 = 96.0%; invalidation 100%; target 132%."
        elif state_80_100_strong:
            active_setup = "80+24H → 100"
            l3_status_label = "STRONG PROMOTION"
            l3_entry = "80 ACCEPTED 24H"
            l3_invalid = m1_levels.get("68")
            l3_target_text = _fmt(m1_levels.get("100")) or "—"
            l3_benchmark = "~82.9%"
            entry_rule = "80 + 24h -> 100: ~82.9% progression strength; 8h is a progression warning, 24h is stronger."
        elif state_80_100:
            active_setup = "80+8H → 100"
            l3_status_label = "SECONDARY"
            l3_entry = "80 ACCEPTED 8H"
            l3_invalid = m1_levels.get("68")
            l3_target_text = _fmt(m1_levels.get("100")) or "—"
            l3_benchmark = "67.5% | N40"
            entry_rule = "80 + 8h -> 100: 27/40 = 67.5% (secondary); do not label 80+8h as an elite setup."
        elif state_68_80:
            active_setup = "68+8H → 80"
            l3_status_label = "PRIMARY"
            l3_entry = "68 ACCEPTED 8H"
            l3_invalid = m1_levels.get("50")
            l3_target_text = _fmt(m1_levels.get("80")) or "—"
            l3_benchmark = "87.5% | N48"
            entry_rule = "68 + 8h -> 80: 42/48 = 87.5%; invalidation reference 50%; target 80%."
        elif current_month_pos == 3 and m3_continuation_triggered:
            active_setup = "M3 RESOLUTION CONTINUATION"
            l3_status_label = "PRIMARY / ROLL RATE"
            l3_entry = "H1 BEYOND M1 EDGE"
            l3_invalid = m1_levels.get("25")
            l3_target_text = _fmt(m1_levels.get("-25")) or "—"
            l3_benchmark = "ROLLING N REQUIRED"
            entry_rule = "First H1 acceptance beyond the full-M1 directional edge during M3; display rolling hit rate and N."
        elif in_m2_reload:
            active_setup = "M2 NORMAL RELOAD AOI"
            l3_status_label = "CONTEXT ONLY"
            l3_entry = "WAIT FOR L1"
            l3_invalid = m1_levels.get("68")
            l3_target_text = "M1 EDGE / STATE DEPENDENT"
            l3_benchmark = "NO STANDALONE ENTRY"
            entry_rule = "M2 25-50% rekey is an AOI/state, not an automatic trade trigger; require L1 execution."
        else:
            active_setup = "M2 SHAPING" if current_month_pos == 2 else "M3 RESOLUTION"
            l3_status_label = "TRACK M1 GEOMETRY"
            l3_entry = "WAIT FOR PROMOTED STATE"
    else:
        active_setup = "BUILDING QUARTER"
        entry_rule = (
            "M1 has not locked on a complete month; wait for the first M2 bar after a complete M1."
        )
    l3_setup = active_setup

    if seed_complete:
        add_level("L3.SEED_DIR_EDGE", "L3", "Seed Directional Edge", seed_dir_edge, "structure")
        add_level("L3.SEED_OPP_EDGE", "L3", "Seed Opposite Edge", seed_opp_edge, "structure")
        add_level("L3.SEED_25", "L3", "Seed 25%", seed25, "rekey")
        add_level("L3.SEED_50", "L3", "Seed 50%", seed50, "rekey")
        add_level("L3.SEED_68", "L3", "Seed 68%", seed68, "rekey")
        add_level("L3.SEED_X25", "L3", "Seed +0.25", seed_x25, "target")
        add_level("L3.SEED_X50", "L3", "Seed +0.50", seed_x50, "target")
    if m1_complete:
        add_level("L3.M1_DIR_EDGE", "L3", "M1 Directional Edge", m1_edge, "structure")
    labels = {
        "25": "M1 25%", "50": "M1 50%", "68": "M1 68%", "80": "M1 80%",
        "100": "M1 100%", "110": "M1 110%", "120": "M1 120%", "132": "M1 132%",
        "168": "M1 168%", "-25": "M1 -25", "-50": "M1 -50", "-85": "M1 -85",
    }
    kinds = {"-25": "extension", "-50": "extension", "-85": "extension"}
    for key, level in m1_levels.items():
        add_level(f"L3.M1_{key}", "L3", labels.get(key, key), level, kinds.get(key, "rekey"))

    quarter_open = q_first_open
    quarter_projection: dict[str, str | None] = {}
    if m1_complete and m1_range is not None and quarter_open is not None:
        for name, mult in QUARTER_SCALE.items():
            span = m1_range * mult
            quarter_projection[f"{name}_up"] = _fmt(quarter_open + span)
            quarter_projection[f"{name}_dn"] = _fmt(quarter_open - span)
            add_level(f"L3.QUARTER_{name}_UP", "L3", f"Quarter +{name}", quarter_open + span, "projection")
            add_level(f"L3.QUARTER_{name}_DN", "L3", f"Quarter -{name}", quarter_open - span, "projection")
    quarter_scale_context = {
        "quarter_range_over_m1_range": {
            "Q25": "1.42x",
            "Q50": "1.72x",
            "Q75": "2.23x",
            "Q90": "2.80x",
        },
        "pilot_decision": "Harness reads the frozen M1 25/50/68/80/100/110/120/132/168 percentage nodes and projects the quarter scale symmetrically from the quarter first open.",
    }

    # Rekey assessment from frozen states only (no new thresholds).
    l1_setup_text = str(l1.get("setup") or "")
    l1_concepts_view = l1.get("concepts") or {}
    l1_rekey_structural = bool(
        l1.get("status") == "LOCKED"
        and "REKEY" in l1_setup_text
        and l1_concepts_view.get("structural_rekey_status") == "STRUCTURAL_CONFIRMED"
    )
    if l1_rekey_structural:
        rekey = {
            "state": "DEVELOPING",
            "basis": [
                f"L1 H1 structure recognized {l1_setup_text}; this is structural recognition only and not M5 confirmation",
                "Required confirmation timeframe is M5; observed confirmation evidence is not sufficient and entry eligibility is NOT_ELIGIBLE",
            ],
            "source_state": "L1",
        }
    elif seed_complete and seed_reload_triggered:
        rekey = {
            "state": "CONFIRMED",
            "basis": ["M1 Seed Reload sequence completed: break, 25-50 revisit, H1 recovery through seed 25"],
            "source_state": "L3.SEED_RELOAD",
        }
    elif m1_complete and m1_levels:
        def beyond(level: Decimal | None) -> bool:
            if level is None:
                return False
            return close_now <= level if m1_dir == 1 else close_now >= level

        if beyond(m1_levels.get("68")):
            rekey = {
                "state": "DEVELOPING",
                "basis": ["M1 close beyond 68% rekey node: frozen 68%+ repair / deeper rekey regime; no standalone entry confirmation"],
                "source_state": "L3.M1",
            }
        elif beyond(m1_levels.get("50")):
            rekey = {
                "state": "DEVELOPING",
                "basis": ["M1 close beyond 50%: frozen 50-68% failure developing zone"],
                "source_state": "L3.M1",
            }
        elif beyond(m1_levels.get("25")):
            rekey = {
                "state": "DEVELOPING",
                "basis": ["M1 close beyond 25%: frozen 25-50% normal macro rotation / rekey zone (AOI, not standalone entry)"],
                "source_state": "L3.M1",
            }
        elif seed_complete and seed_break_triggered:
            rekey = {
                "state": "DEVELOPING",
                "basis": ["M1 Seed Break triggered; reload visit/recovery has not completed"],
                "source_state": "L3.SEED_BREAK",
            }
        else:
            rekey = {
                "state": "NOT_ACTIVE",
                "basis": ["No frozen rekey trigger is active at the evaluation cutoff"],
                "source_state": "NONE",
            }
    elif seed_complete and seed_break_triggered:
        rekey = {
            "state": "DEVELOPING",
            "basis": ["M1 Seed Break triggered; reload visit/recovery has not completed"],
            "source_state": "L3.SEED_BREAK",
        }
    elif quarter_gate_incomplete:
        rekey = {
            "state": "INCOMPLETE",
            "basis": ["A required L3 window is incomplete; rekey state cannot be confirmed"],
            "source_state": "DATA_QUALITY",
        }
    else:
        rekey = {
            "state": "NOT_ACTIVE",
            "basis": ["No frozen rekey trigger is active at the evaluation cutoff"],
            "source_state": "NONE",
        }

    # Determine L3 status.
    cutoff_quarter_key = (cutoff_ny.year, (cutoff_ny.month - 1) // 3 + 1)
    stale_quarter = stale and cutoff_quarter_key != quarter_key
    if stale_quarter:
        l3_status = "STALE"
        l3_reason = "NO_BARS_IN_CURRENT_QUARTER_FOR_CUTOFF"
        rekey = {
            "state": "STALE",
            "basis": ["No bars exist in the quarter containing the selected cutoff"],
            "source_state": "DATA_QUALITY",
        }
    elif quarter_gate_incomplete:
        l3_status = "INCOMPLETE"
        l3_reason = "REQUIRED_HISTORICAL_WINDOW_INCOMPLETE"
    elif m1_complete and seed_complete and (prior_status != "BUILDING" or quarter_prior_locked or current_month_pos >= 2):
        l3_status = "LOCKED"
        l3_reason = None
    elif seed_complete and current_month_pos == 1:
        l3_status = "LOCKED" if not seed_break_triggered or seed_reload_triggered else "LOCKED"
        l3_reason = None
    else:
        l3_status = "BUILDING"
        l3_reason = "BUILDING_QUARTER"

    def _decorate_rekey(entry: dict[str, Any]) -> dict[str, Any]:
        out = dict(entry)
        source = str(entry.get("source_state") or "NONE")
        if source == "L1":
            evidence = dict(l1_concepts_view.get("observed_confirmation_evidence") or {})
            out.update(
                {
                    "structural_state": l1_concepts_view.get("structural_rekey_status"),
                    "required_confirmation_timeframe": l1_concepts_view.get("required_confirmation_timeframe"),
                    "confirmation_status": evidence.get("status"),
                    "confirmation_observed": bool(evidence.get("observed")),
                    "confirmation_evidence": evidence,
                    "entry_eligibility": l1_concepts_view.get("entry_eligibility", "NOT_ELIGIBLE"),
                    "entry_eligibility_reason": l1_concepts_view.get("entry_eligibility_reason"),
                    "invalidation": l1_concepts_view.get("invalidation"),
                }
            )
        elif source == "L3.SEED_RELOAD":
            evidence = seed_recovery_event or seed_completion_event
            out.update(
                {
                    "structural_state": "CONFIRMED",
                    "required_confirmation_timeframe": "H1",
                    "confirmation_status": "OBSERVED",
                    "confirmation_observed": True,
                    "confirmation_evidence": evidence,
                    "entry_eligibility": "NOT_ELIGIBLE",
                    "entry_eligibility_reason": "L3_STRUCTURAL_STATE_ONLY_REQUIRES_L1_EXECUTION",
                    "invalidation": {
                        "price": _fmt(seed68),
                        "status": "DEFINED" if seed68 is not None else "NONE",
                        "rule": "seed 68%",
                    },
                }
            )
        elif source in ("L3.M1", "L3.SEED_BREAK"):
            evidence = seed_break_event if source == "L3.SEED_BREAK" else {
                "event": "M1_H1_CLOSE_PATTERN",
                "timestamp": _iso(last.close_time),
                "candle_open": _iso(last.open_time),
                "candle_close": _iso(last.close_time),
                "evidence": {"close": _fmt(last.close)},
            }
            out.update(
                {
                    "structural_state": "DEVELOPING",
                    "required_confirmation_timeframe": "H1",
                    "confirmation_status": "NOT_CONFIRMED",
                    "confirmation_observed": False,
                    "confirmation_evidence": evidence,
                    "entry_eligibility": "NOT_ELIGIBLE",
                    "entry_eligibility_reason": "REKEY_DEVELOPING_NOT_CONFIRMED",
                    "invalidation": {
                        "price": _fmt(l3_invalid),
                        "status": "DEFINED" if l3_invalid is not None else "NONE",
                        "rule": "frozen setup interface",
                    },
                }
            )
        else:
            out.update(
                {
                    "structural_state": entry.get("state"),
                    "required_confirmation_timeframe": None,
                    "confirmation_status": "NOT_APPLICABLE",
                    "confirmation_observed": False,
                    "confirmation_evidence": None,
                    "entry_eligibility": "NOT_ELIGIBLE",
                    "entry_eligibility_reason": "NO_CONFIRMED_REKEY_STATE",
                    "invalidation": {
                        "price": _fmt(l3_invalid),
                        "status": "DEFINED" if l3_invalid is not None else "NONE",
                    },
                }
            )
        return out

    rekey = _decorate_rekey(rekey)

    l3: dict[str, Any] = {
        "status": l3_status,
        "reason": l3_reason,
        "completeness_state": "INCOMPLETE" if quarter_gate_incomplete else "COMPLETE",
        "quarter": {
            "year": q_year,
            "quarter": q_num,
            "month_position": current_month_pos,
            "phase": {1: "M1 SEED / PATH", 2: "M2 SHAPING", 3: "M3 RESOLUTION"}[current_month_pos],
            "quarter_first_open": _fmt(quarter_open),
            "trading_days_in_m1_seen": q_trade_day,
        },
        "seed": {
            "status": seed_status,
            "high": _fmt(seed_high),
            "low": _fmt(seed_low),
            "open": _fmt(seed_open),
            "close": _fmt(seed_close),
            "range": _fmt(seed_range),
            "direction": "BULL" if seed_dir == 1 else "BEAR" if seed_dir == -1 else "—",
            "directional_edge": _fmt(seed_dir_edge),
            "opposite_edge": _fmt(seed_opp_edge),
            "rekey_25": _fmt(seed25),
            "rekey_50": _fmt(seed50),
            "rekey_68": _fmt(seed68),
            "target_025": _fmt(seed_x25),
            "target_050": _fmt(seed_x50),
            "break_triggered": bool(seed_complete and seed_break_triggered),
            "reload_visited": bool(seed_complete and seed_reload_visited),
            "reload_triggered": bool(seed_complete and seed_reload_triggered),
            "reload_invalidated": bool(seed_complete and seed_reload_invalidated),
            "break_invalidated": bool(seed_complete and seed_break_invalidated),
            "seed_dates": sorted(day.isoformat() for day in seed_dates),
            "established_event": seed_established_event,
            "break_event": seed_break_event,
            "revisit_event": seed_revisit_event,
            "recovery_event": seed_recovery_event,
            "completion_event": seed_completion_event,
            "reload_invalidation_event": seed_reload_invalidation_event,
            "break_invalidation_event": seed_break_invalidation_event,
            "events": [
                event
                for event in (
                    seed_established_event,
                    seed_break_event,
                    seed_revisit_event,
                    seed_recovery_event,
                    seed_completion_event,
                    seed_break_invalidation_event,
                    seed_reload_invalidation_event,
                )
                if event is not None
            ],
            "chronology_policy": (
                "Each event is evaluated on its completed H1 candle; break, revisit and recovery each carry timestamp and evidence. A recovery close must be on the revisit candle or a later candle; an earlier close (including the break close) can never satisfy recovery."
            ),
            "completeness": seed_final,
            "required_window": "D1-D3 of quarter first month",
        },
        "quarter_prior": {
            "status": prior_status,
            "window": "D2 open → D11 close",
            "d2_open": _fmt(d2_open),
            "direction": (
                "BULL" if quarter_prior_dir == 1 else "BEAR" if quarter_prior_dir == -1 else "—"
            ),
            "sample": "Full sample 60/84 = 71.4% (development ~70%, 2019+ ~74%)",
            "interpretation": "Prior, not a deterministic destination law.",
            "locked_on_trading_day": quarter_prior_locked_day if quarter_prior_locked else None,
            "completeness": prior_final,
            "required_window": "D1-D11 of quarter first month",
        },
        "m1": {
            "status": m1_status,
            "high": _fmt(m1_high),
            "low": _fmt(m1_low),
            "range": _fmt(m1_range),
            "open": _fmt(m1_open),
            "close": _fmt(m1_close),
            "direction": "BULL" if m1_dir == 1 else "BEAR" if m1_dir == -1 else "—",
            "directional_edge": _fmt(m1_edge) if m1_complete else None,
            "opposite_edge": _fmt(m1_opp_edge) if m1_complete else None,
            "orientation": "0% = M1 directional extreme; 100% = opposite M1 extreme; negative = continuation; positive = rekey/pullback",
            "levels": {key: _fmt(value) for key, value in m1_levels.items()},
            "completeness": m1_final,
            "required_window": f"Full M1 month {q_year}-{m1_month:02d}",
        },
        "quarter_projection": quarter_projection,
        "quarter_scale_context": quarter_scale_context,
        "acceptance": {
            "status": (
                "LOCKED"
                if m1_complete
                else "BUILDING"
                if m1_status == "BUILDING"
                else "INCOMPLETE"
                if m1_status == "INCOMPLETE"
                else "UNAVAILABLE"
            ),
            "unit": "consecutive completed H1 closes beyond node",
            "counts": dict(acc),
            "hours_required": str(_PROMOTION_AGE_HOURS),
            "gaps_detected": len(acceptance_gaps),
            "gap_resets": acceptance_gaps[:8],
            "states": {
                "68+8h->80": {"active": state_68_80, "sample": "42/48 = 87.5%", "standing": "PROMOTED"},
                "80+8h->100": {"active": state_80_100, "sample": "27/40 = 67.5%", "standing": "SECONDARY"},
                "80+24h->100": {"active": state_80_100_strong, "sample": "~82.9%", "standing": "STRONGER PROMOTION"},
                "120+8h->132": {"active": state_120_132, "sample": "24/25 = 96.0%", "standing": "PRIMARY (small N)"},
                "132_decision": {"active": state_132_decision, "automatic_168": "NO", "standing": "PARKED"},
            },
        },
        "m3_continuation_triggered": bool(m1_complete and m3_continuation_triggered),
        "m2_reload_aoi": in_m2_reload,
        "rekey": rekey,
        "setup": l3_setup,
        "status_label": l3_status_label,
        "entry": l3_entry,
        "entry_rule": entry_rule,
        "invalidation": _fmt(l3_invalid),
        "target": l3_target_text,
        "benchmark": l3_benchmark,
        "reach_statistics": {
            "source": "CEREBUS_XAU_FINAL_MODEL_FREEZE_V1.md §4 (M2/M3 reach, 86 complete quarters 2004 Q3-2025 Q4)",
            "levels": {
                "25%": "95.3%", "50%": "80.2%", "68%": "65.1%", "80%": "54.7%",
                "100%": "43.0%", "110%": "39.5%", "120%": "34.9%", "132%": "30.2%", "168%": "12.8%",
                "directional -25": "60.5%", "directional -50": "48.8%", "directional -85": "31.4%",
            },
            "interpretation": "25-50% normal macro rotation; 50-68% failure developing; 68%+ repair/deeper rekey regime.",
        },
        "research_status": "FROZEN_RESEARCH / indicator interface; statistics are historical conditional completion, not trade WR",
    }

    # -- aggregate state ---------------------------------------------------
    layer_statuses = [l1.get("status"), l2.get("status"), l3.get("status")]
    if stale:
        aggregate_state = "STALE"
    elif any(status == "INCOMPLETE" for status in layer_statuses):
        aggregate_state = "INCOMPLETE"
    elif all(status == "UNAVAILABLE" for status in layer_statuses):
        aggregate_state = "UNAVAILABLE"
    elif any(status in ("UNAVAILABLE", "BUILDING") for status in layer_statuses):
        aggregate_state = "BUILDING"
    elif l1.get("status") == "LOCKED" and l2.get("status") == "LOCKED" and l3.get("status") == "LOCKED":
        aggregate_state = "LOCKED"
    else:
        aggregate_state = "BUILDING"

    evaluation_bar = {
        "open_time": _iso(last.open_time),
        "close_time": _iso(last.close_time),
        "close": _fmt(last.close),
        "bars_in_window": len(bars),
        "first_bar": _iso(bars[0].open_time),
        "first_bar_close": _iso(bars[0].close_time),
        "provider": provider,
    }

    return {
        "contract": GOLD_STRUCTURE_CONTRACT,
        "status": "AVAILABLE",
        "state": aggregate_state,
        "instrument_id": instrument_id,
        "provider": provider,
        "available_providers": list(available_providers) if available_providers else ([provider] if provider else []),
        "timeframe": timeframe,
        "clock": "America/New_York",
        "cutoff": _iso(cutoff_dt),
        "source_note": source_note
        or f"Recorded {provider or 'unknown'} H1 bars; evaluation cutoff {_iso(cutoff_dt)}; evaluation bar {_iso(last.open_time)}.",
        "evaluation_bar": evaluation_bar,
        "replay_cursor": cursor,
        "data_quality": {
            "state": aggregate_state,
            "stale": stale,
            "cutoff": _iso(cutoff_dt),
            "last_bar_close": _iso(last.close_time),
            "expected_slots_after_last_close": len(expected_after),
            "missing_required_windows": missing_required_windows,
            "provider": provider,
            "bars_in_window": len(bars),
        },
        "layers": {"L1": l1, "L2": l2, "L3": l3},
        "levels": levels,
        "monday_london_range": {
            "status": "UNAVAILABLE",
            "reason": "CANONICAL_GAP_LONDON_MLR",
            "canonical_gap": "GAP-2",
            "note": "Monday London Range has no canonical bounds in sessions_canonical.json; Gold Monday Range (Sunday 17:00 -> Monday 17:00 NY) is a different object and is never substituted.",
        },
        "m5_evidence": {
            "provider": provider,
            "available": bool(m5_bars),
            "bars_completed_by_cutoff": len(m5_bars),
            "source_timeframe": l1_source_timeframe,
            "first_completed": m5_bar_payload(m5_bars[0] if m5_bars else None),
            "last_completed": m5_bar_payload(m5_bars[-1] if m5_bars else None),
            "final_asian_candle": l1.get("final_m5_candle"),
            "final_asian_candle_rule": "19:00-03:00 America/New_York session; final M5 candle opens at 02:55 NY and closes at 03:00 NY",
            "l1_confirmation_status": (l1.get("concepts") or {}).get("observed_confirmation_evidence", {}).get("status"),
            "l1_confirmation_rule_status": (l1.get("concepts") or {}).get("observed_confirmation_evidence", {}).get("rule_status"),
            "note": "M5 bars are used only from the selected provider and only after bar close <= cutoff; no M1 candles are manufactured from M5.",
        },
        "quarter_zone": {
            "status": "UNAVAILABLE",
            "reason": "CANONICAL_QUARTER_MAPPING_UNAVAILABLE",
            "note": "Canonical quarter-zone mapping is not materialised; no quarter-zone ladder price, entry or completion probability is invented.",
        },
        "sources": list(GOLD_SOURCES),
        "limitations": list(_LIMITATIONS),
        "calculation_requirements": GOLD_CALCULATION_REQUIREMENTS,
        "model_card": dict(GOLD_MODEL_CARD),
    }


class GoldStructureService:
    """Read recorded H1 bars from the durable store and compute the structure."""

    def __init__(self, store: Any, *, instrument_id: str = "XAUUSD") -> None:
        self._store = store
        self._instrument_id = instrument_id

    def providers(self, timeframe: str | None = "H1") -> tuple[dict[str, Any], ...]:
        if not hasattr(self._store, "provider_stats"):
            # Fallback for the in-memory store: derive providers from stats.
            if hasattr(self._store, "series_stats"):
                rows = self._store.series_stats(self._instrument_id)
                result = []
                for row in rows:
                    if timeframe is not None and str(row.get("timeframe")) != timeframe:
                        continue
                    provider = str(row.get("provider_id") or row.get("provider") or "")
                    result.append(
                        {
                            "provider_id": provider,
                            "timeframe": str(row.get("timeframe")),
                            "bars": int(row.get("bars", 0)),
                            "first_open": str(row.get("first_open")),
                            "last_open": str(row.get("last_open")),
                        }
                    )
                return tuple(sorted(result, key=lambda r: (r["provider_id"], r["timeframe"])))
            return ()
        try:
            rows = self._store.provider_stats(self._instrument_id, timeframe=timeframe)
        except TypeError:
            rows = self._store.provider_stats(self._instrument_id)
        result = []
        for row in rows:
            provider = str(row.get("provider_id") or row.get("provider") or "")
            if timeframe is not None and str(row.get("timeframe")) != timeframe:
                continue
            result.append(
                {
                    "provider_id": provider,
                    "timeframe": str(row.get("timeframe")),
                    "bars": int(row.get("bars", 0)),
                    "first_open": str(row.get("first_open")),
                    "last_open": str(row.get("last_open")),
                }
            )
        return tuple(sorted(result, key=lambda r: (r["provider_id"], r["timeframe"])))

    def compute(
        self,
        *,
        lookback_days: int = 400,
        as_of: datetime | None = None,
        provider: str | None = None,
    ) -> dict[str, Any]:
        cutoff = _parse_datetime(as_of) if as_of is not None else None
        stats = self.providers("H1")
        providers = tuple(sorted({row["provider_id"] for row in stats if row["provider_id"]}))
        if provider is not None:
            selected = provider
            if selected not in providers:
                return _unavailable_payload(
                    instrument_id=self._instrument_id,
                    timeframe="H1",
                    provider=selected,
                    available_providers=providers,
                    reason="PROVIDER_NOT_AVAILABLE",
                    cutoff=cutoff,
                    source_note=None,
                    replay_cursor=None,
                )
        elif len(providers) > 1:
            return _unavailable_payload(
                instrument_id=self._instrument_id,
                timeframe="H1",
                provider=None,
                available_providers=providers,
                reason="PROVIDER_SELECTION_REQUIRED",
                cutoff=cutoff,
                source_note=None,
                replay_cursor=None,
            )
        else:
            selected = providers[0] if providers else None

        # Without an explicit cutoff use the latest recorded close of the
        # selected provider so the default historical view is deterministic.
        if cutoff is None:
            if selected is not None:
                latest_rows = self._store.series_window(
                    self._instrument_id, "H1", limit=1, provider_id=selected
                )
                if latest_rows:
                    cutoff = latest_rows[-1].close_time
                    if isinstance(cutoff, str):
                        cutoff = _parse_datetime(cutoff)
            if cutoff is None:
                cutoff = datetime.now(UTC)

        start = cutoff - timedelta(days=max(1, int(lookback_days)))
        raw_records: tuple[Any, ...] = ()
        records: tuple[Any, ...] = ()
        latest_open: datetime | None = None
        if selected is not None:
            for row in stats:
                if row.get("provider_id") == selected and row.get("last_open"):
                    value = row["last_open"]
                    latest_open = (
                        value
                        if isinstance(value, datetime)
                        else _parse_datetime(str(value))
                    )
                    break
            raw_records = self._store.series_window(
                self._instrument_id,
                "H1",
                start=_iso(start),
                end=_iso(cutoff),
                limit=12000,
                provider_id=selected,
            )
            # Only observations completed at or before the cutoff may enter
            # the replay evaluation or its cursor.  A bar that opened before
            # the cutoff but closes after it is still future information.
            completed: list[Any] = []
            for record in raw_records:
                close_raw = getattr(record, "close_time", None)
                if close_raw is None:
                    continue
                close_dt = (
                    close_raw
                    if isinstance(close_raw, datetime)
                    else _parse_datetime(str(close_raw))
                )
                if close_dt.astimezone(UTC) <= cutoff:
                    completed.append(record)
            records = tuple(completed)

        # Replay cursor: previous/next H1 evaluation bars for the selected
        # provider, independent of whether next is already visible.
        cursor: dict[str, Any] | None = None
        if selected is not None and hasattr(self._store, "series_window"):
            visible = list(records)
            if visible:
                last_open = visible[-1].open_time
                if isinstance(last_open, str):
                    last_open = _parse_datetime(last_open)
                last_close = getattr(visible[-1], "close_time", None)
                last_close_dt = (
                    last_close
                    if isinstance(last_close, datetime)
                    else _parse_datetime(str(last_close))
                    if last_close is not None
                    else last_open + H1_DELTA
                )
                # series_window(limit=...) returns the tail of the window;
                # search in bounded 14-day chunks (fewer than 500 H1 bars)
                # and take the first record to obtain the NEXT bar, not the
                # last recorded bar overall.
                next_close = None
                search_start = last_open + H1_DELTA
                if latest_open is not None and search_start <= latest_open:
                    cursor_start = search_start
                    while cursor_start <= latest_open:
                        search_end = min(
                            cursor_start + timedelta(days=14),
                            latest_open + H1_DELTA,
                        )
                        window_rows = self._store.series_window(
                            self._instrument_id,
                            "H1",
                            start=_iso(cursor_start),
                            end=_iso(search_end),
                            limit=500,
                            provider_id=selected,
                        )
                        if window_rows:
                            nxt = window_rows[0]
                            next_open = nxt.open_time
                            if isinstance(next_open, str):
                                next_open = _parse_datetime(next_open)
                            next_close = next_open + H1_DELTA
                            break
                        cursor_start = search_end
                first_open = visible[0].open_time
                if isinstance(first_open, str):
                    first_open = _parse_datetime(first_open)
                previous_close = None
                if len(visible) >= 2:
                    prev = visible[-2]
                    po = prev.open_time
                    if isinstance(po, str):
                        po = _parse_datetime(po)
                    pclose = getattr(prev, "close_time", None)
                    if pclose is not None:
                        previous_close = (
                            pclose
                            if isinstance(pclose, datetime)
                            else _parse_datetime(str(pclose))
                        )
                    else:
                        previous_close = po + H1_DELTA
                cursor = {
                    "cutoff": _iso(cutoff),
                    "evaluation_bar": {
                        "open_time": _iso(last_open),
                        "close_time": _iso(last_close_dt),
                    },
                    "first_bar": _iso(first_open),
                    "last_bar": _iso(last_open),
                    "previous_eval_close": _iso(previous_close) if previous_close else None,
                    "next_eval_close": _iso(next_close) if next_close else None,
                    "provider": selected,
                    "available_providers": list(providers),
                    "timeframe": "H1",
                }

        first = records[0].open_time if records else None
        last = records[-1].open_time if records else None
        if isinstance(first, datetime):
            first_text = _iso(first)
        else:
            first_text = first
        if isinstance(last, datetime):
            last_text = _iso(last)
        else:
            last_text = last
        # Completed M5 bars from the same provider/cutoff refine L1 (Asian
        # 19:00-03:00 NY range and final 02:55 candle).  A bounded 60-day
        # window is enough for the 20-session L1 relative lookback.
        m5_records: tuple[Any, ...] = ()
        m5_window_start = cutoff - timedelta(days=min(max(1, int(lookback_days)), 60))
        if selected is not None and hasattr(self._store, "series_window"):
            try:
                raw_m5 = self._store.series_window(
                    self._instrument_id,
                    "M5",
                    start=_iso(m5_window_start),
                    end=_iso(cutoff),
                    limit=30000,
                    provider_id=selected,
                )
            except Exception:
                raw_m5 = []
            completed_m5: list[Any] = []
            for record in raw_m5:
                close_raw = getattr(record, "close_time", None)
                if close_raw is None:
                    continue
                close_dt = (
                    close_raw
                    if isinstance(close_raw, datetime)
                    else _parse_datetime(str(close_raw))
                )
                if close_dt.astimezone(UTC) <= cutoff:
                    completed_m5.append(record)
            m5_records = tuple(completed_m5)

        note = (
            f"Recorded {selected or 'unknown'} H1 bars; imported window "
            f"{first_text} .. {last_text}; cutoff {_iso(cutoff)}; "
            f"completed M5 bars in 60-day refinement window: {len(m5_records)}."
            if records
            else None
        )
        return compute_gold_structure(
            raw_records,
            instrument_id=self._instrument_id,
            timeframe="H1",
            provider=selected,
            source_note=note,
            cutoff=cutoff,
            available_providers=providers,
            replay_cursor=cursor,
            m5_records=m5_records,
        )
