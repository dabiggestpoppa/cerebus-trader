"""XAU Gold calculations — L1 / L2 / L3 structural state (BA-59).

Implements the *supported* calculations from the CEREBUS Gold sources:

* ``corpus/models/xau/CEREBUS_XAU_FINAL_MODEL_FREEZE_V1.md``
* ``corpus/indicators/xau/CEREBUS_XAU_L1_L2_L3_FINAL_V1.pine``
* ``corpus/canonical/models/XAU_GAME_L1_L2_L3_MODEL_CARD_V1.md``
* ``corpus/canonical/setups/XAU_QUARTER_ZONE_OPERATOR_CARD_V1.md``

Rules implemented exactly as the Pine source states them, with its own clock
conventions (America/New_York):

L1 (daily)
  * Asian range session 19:00-03:00 NY; absolute tiers <=32 / <=58 / <=95,
    else NO-GO; relative consumption vs the median of the last 20 completed
    sessions (UNDER <0.75, NORMAL <=1.25, else OVER); 32/68% extensions.
L2 (weekly)
  * Monday range Sunday 17:00 -> Monday 17:00 NY; tiers <=18.13 / <=51.70,
    else T3; weekly consumption vs the median of the last 26 completed weeks
    (UNDER <0.411, NORMAL <=0.765, else OVER); week location thirds;
    Tuesday 15:00 NY path lock; legacy weekly state; delivery-day context.
L3 (quarter / month)
  * D1-D3 path seed (trading days 1-3 of the quarter's first month) and its
    directional edge, 25/50/68 rekey nodes and +0.25/+0.50 targets;
  * D2-D11 quarter direction prior (D2 open -> D11 close);
  * Full-M1 range and directional geometry (25/50/68/80/100/110/120/132/168
    and -25/-50/-85 extensions), quarter scale projection (1.42/1.72/2.23/
    2.80 x M1 range);
  * H1 acceptance counters beyond 68/80/100/120/132 and the promoted states
    68+8h->80, 80+8h/24h->100, 120+8h->132, 132 deep decision (no automatic
    132->168);
  * M1 Seed Break, M1 Seed Reload and M3 Resolution Continuation triggers;
  * M2 Normal Reload AOI as context only.

Every calculation is chronological: state is derived only from bars that
closed at or before the evaluation bar.  A missing input stays explicitly
unavailable; no threshold is invented.

This module is deterministic and does no I/O.  The service layer reads the
recorded H1 bars from the durable observation store and passes them here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from statistics import median
from typing import Any, Sequence
from zoneinfo import ZoneInfo

__all__ = [
    "GoldBar",
    "GoldStructureService",
    "compute_gold_structure",
    "GOLD_STRUCTURE_CONTRACT",
]

GOLD_STRUCTURE_CONTRACT = "BA59_GOLD_STRUCTURE_V1"
NY = ZoneInfo("America/New_York")

# -- frozen thresholds from the Pine source (no invented values) -----------
L1_T1_MAX = Decimal("32.0")
L1_T2_MAX = Decimal("58.0")
L1_T3_MAX = Decimal("95.0")
L1_REL_LOOKBACK = 20
L1_REL_UNDER_MAX = Decimal("0.75")
L1_REL_NORMAL_MAX = Decimal("1.25")

L2_T1_MAX = Decimal("18.13")
L2_T2_MAX = Decimal("51.70")
L2_NORMAL_LOOKBACK = 26
L2_UNDER_MAX = Decimal("0.411")
L2_NORMAL_MAX = Decimal("0.765")

_PROMOTION_AGE_HOURS = Decimal("8")

#: Quarter scale multiples frozen in the source (Q50, Q75, Q90).
QUARTER_SCALE = {
    "Q50": Decimal("1.72"),
    "Q75": Decimal("2.23"),
    "Q90": Decimal("2.80"),
}

#: Monthly / M1 reach statistics (research context only, never calcuated).
_LIMITATIONS: tuple[str, ...] = (
    "Quarter zone ladder and quarter mapping are not canonically materialised; "
    "no quarter-zone entry price is emitted.",
    "Completion statistics are research context, not trade probabilities.",
    "Calculations use recorded Dukascopy H1 bars only; no intrabar M1 refinement.",
)

_Q = Decimal("0.01")


def _d(value: Any) -> Decimal:
    return Decimal(str(value)).quantize(_Q, rounding=ROUND_HALF_UP)


def _fmt(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return format(value.quantize(_Q, rounding=ROUND_HALF_UP), "f")


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class GoldBar:
    open_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal


def _median(values: Sequence[Decimal]) -> Decimal | None:
    if not values:
        return None
    return Decimal(median(values))


def _level_pct(edge: Decimal, m1_range: Decimal, direction: int, pct: str) -> Decimal:
    return edge - Decimal(direction) * m1_range * Decimal(pct) / Decimal(100)


def _level_ext(edge: Decimal, m1_range: Decimal, direction: int, mult: str) -> Decimal:
    return edge + Decimal(direction) * m1_range * Decimal(mult)


def _parse_bars(records: Sequence[Any]) -> list[GoldBar]:
    bars: list[GoldBar] = []
    for record in records:
        if isinstance(record, GoldBar):
            bars.append(record)
            continue
        opened = record.open_time
        if isinstance(opened, str):
            opened = datetime.fromisoformat(opened.replace("Z", "+00:00"))
        if opened.tzinfo is None:
            opened = opened.replace(tzinfo=timezone.utc)
        bars.append(
            GoldBar(
                open_time=opened.astimezone(timezone.utc),
                open=_d(record.open_price if hasattr(record, "open_price") else record.open),
                high=_d(record.high_price if hasattr(record, "high_price") else record.high),
                low=_d(record.low_price if hasattr(record, "low_price") else record.low),
                close=_d(record.close_price if hasattr(record, "close_price") else record.close),
            )
        )
    bars.sort(key=lambda bar: bar.open_time)
    return bars


def _week_key(ny: datetime) -> date:
    """Monday date (NY) of the gold trading week that contains this bar."""

    weekday = ny.weekday()
    if weekday == 6:  # Sunday evening opens the next week
        return ny.date() + timedelta(days=1)
    if weekday == 5:  # Saturday (not expected in data)
        return ny.date() + timedelta(days=2)
    return ny.date() - timedelta(days=weekday)


def _in_monday_range(ny: datetime) -> bool:
    return (ny.weekday() == 6 and ny.hour >= 17) or (
        ny.weekday() == 0 and ny.hour < 17
    )


def _asian_session_date(ny: datetime) -> date | None:
    if 19 <= ny.hour <= 23:
        return ny.date() + timedelta(days=1)
    if 0 <= ny.hour < 3:
        return ny.date()
    return None


def compute_gold_structure(
    records: Sequence[Any],
    *,
    instrument_id: str = "XAUUSD",
    timeframe: str = "H1",
    provider: str | None = None,
    source_note: str | None = None,
) -> dict[str, Any]:
    """Compute the supported Gold L1/L2/L3 structural state from H1 bars."""

    bars = _parse_bars(records)
    if not bars:
        return {
            "contract": GOLD_STRUCTURE_CONTRACT,
            "status": "UNAVAILABLE",
            "instrument_id": instrument_id,
            "reason": "NO_RECORDED_H1_BARS",
            "sources": [
                "corpus/models/xau/CEREBUS_XAU_FINAL_MODEL_FREEZE_V1.md",
                "corpus/indicators/xau/CEREBUS_XAU_L1_L2_L3_FINAL_V1.pine",
                "corpus/canonical/models/XAU_GAME_L1_L2_L3_MODEL_CARD_V1.md",
                "corpus/canonical/setups/XAU_QUARTER_ZONE_OPERATOR_CARD_V1.md",
            ],
            "limitations": list(_LIMITATIONS),
        }

    last = bars[-1]
    last_ny = last.open_time.astimezone(NY)

    # ------------------------------------------------------------------ pass
    # Chronological pass building every state from bars closed so far.
    quarter_key: tuple[int, int] | None = None
    q_trade_day = 0
    q_first_open: Decimal | None = None
    d2_open: Decimal | None = None
    quarter_prior_dir = 0
    quarter_prior_locked = False
    quarter_prior_locked_day: int | None = None
    seed_high: Decimal | None = None
    seed_low: Decimal | None = None
    seed_open: Decimal | None = None
    seed_close: Decimal | None = None
    seed_range: Decimal | None = None
    seed_dir = 0
    seed_locked = False
    m1_high_work: Decimal | None = None
    m1_low_work: Decimal | None = None
    m1_open: Decimal | None = None
    m1_close: Decimal | None = None
    m1_high: Decimal | None = None
    m1_low: Decimal | None = None
    m1_range: Decimal | None = None
    m1_dir = 0
    m1_locked = False
    acc = {"68": 0, "80": 0, "100": 0, "120": 0, "132": 0}
    seed_break_triggered = False
    seed_reload_visited = False
    seed_reload_triggered = False
    m3_continuation_triggered = False
    last_ny_date: date | None = None
    prev_close: Decimal | None = None
    prev_month_pos: int | None = None

    # L1 asian session tracking
    asian_date: date | None = None
    asian_high: Decimal | None = None
    asian_low: Decimal | None = None
    asian_sessions: list[tuple[date, Decimal, Decimal]] = []

    # L2 weekly tracking
    weeks: dict[date, dict[str, Any]] = {}
    week_order: list[date] = []
    current_week: date | None = None
    week_hi: Decimal | None = None
    week_lo: Decimal | None = None
    mr_hi_work: Decimal | None = None
    mr_lo_work: Decimal | None = None
    mr_locked: dict[date, tuple[Decimal, Decimal]] = {}
    week_bars: dict[date, list[GoldBar]] = {}

    for bar in bars:
        ny = bar.open_time.astimezone(NY)
        ny_date = ny.date()
        weekday = ny.weekday()
        month = ny.month
        month_pos = ((month - 1) % 3) + 1
        quarter_num = (month - 1) // 3 + 1
        q_key = (ny.year, quarter_num)

        # -- L1 asian range ------------------------------------------------
        session_date = _asian_session_date(ny)
        if session_date is not None:
            if asian_date != session_date:
                if asian_date is not None and asian_high is not None and asian_low is not None:
                    asian_sessions.append((asian_date, asian_high, asian_low))
                asian_date = session_date
                asian_high = bar.high
                asian_low = bar.low
            else:
                asian_high = max(asian_high, bar.high)  # type: ignore[arg-type]
                asian_low = min(asian_low, bar.low)  # type: ignore[arg-type]

        # -- L2 weekly buckets --------------------------------------------
        w_key = _week_key(ny)
        if w_key != current_week:
            if current_week is not None and week_hi is not None and week_lo is not None:
                if current_week in weeks:
                    weeks[current_week]["week_hi"] = week_hi
                    weeks[current_week]["week_lo"] = week_lo
            current_week = w_key
            week_hi = bar.high
            week_lo = bar.low
            mr_hi_work = None
            mr_lo_work = None
            weeks[w_key] = {"week_hi": bar.high, "week_lo": bar.low}
            week_order.append(w_key)
            week_bars[w_key] = []
        else:
            week_hi = max(week_hi, bar.high)  # type: ignore[arg-type]
            week_lo = min(week_lo, bar.low)  # type: ignore[arg-type]
            weeks[w_key]["week_hi"] = week_hi
            weeks[w_key]["week_lo"] = week_lo
        week_bars[w_key].append(bar)
        if _in_monday_range(ny):
            if mr_hi_work is None or mr_lo_work is None:
                mr_hi_work = bar.high
                mr_lo_work = bar.low
            else:
                mr_hi_work = max(mr_hi_work, bar.high)
                mr_lo_work = min(mr_lo_work, bar.low)
            mr_locked.pop(w_key, None)
        elif mr_hi_work is not None and mr_lo_work is not None and w_key not in mr_locked:
            mr_locked[w_key] = (mr_hi_work, mr_lo_work)

        # -- L3 quarter state ---------------------------------------------
        if q_key != quarter_key:
            quarter_key = q_key
            q_trade_day = 0
            q_first_open = None
            d2_open = None
            quarter_prior_dir = 0
            quarter_prior_locked = False
            quarter_prior_locked_day = None
            seed_high = seed_low = seed_open = seed_close = seed_range = None
            seed_dir = 0
            seed_locked = False
            m1_high_work = m1_low_work = m1_open = m1_close = None
            m1_high = m1_low = m1_range = None
            m1_dir = 0
            m1_locked = False
            acc = {"68": 0, "80": 0, "100": 0, "120": 0, "132": 0}
            seed_break_triggered = False
            seed_reload_visited = False
            seed_reload_triggered = False
            m3_continuation_triggered = False
            last_ny_date = None
            prev_month_pos = None

        # A new NY weekday in the quarter's first month counts once.
        if (
            month_pos == 1
            and ny_date != last_ny_date
            and weekday < 5
        ):
            q_trade_day += 1
            if q_trade_day == 1:
                q_first_open = bar.open
                seed_open = bar.open
                m1_open = bar.open
            if q_trade_day == 2:
                d2_open = bar.open
            if q_trade_day == 4 and not seed_locked and seed_high is not None and seed_low is not None:
                seed_range = seed_high - seed_low
                seed_dir = 1 if (seed_close is not None and seed_open is not None and seed_close >= seed_open) else -1
                seed_locked = True
            if q_trade_day == 12 and not quarter_prior_locked and d2_open is not None and prev_close is not None:
                quarter_prior_dir = 1 if prev_close >= d2_open else -1
                quarter_prior_locked = True
                quarter_prior_locked_day = q_trade_day
        if ny_date != last_ny_date:
            last_ny_date = ny_date

        if month_pos == 1:
            m1_high_work = bar.high if m1_high_work is None else max(m1_high_work, bar.high)
            m1_low_work = bar.low if m1_low_work is None else min(m1_low_work, bar.low)
            if 1 <= q_trade_day <= 3:
                seed_high = bar.high if seed_high is None else max(seed_high, bar.high)
                seed_low = bar.low if seed_low is None else min(seed_low, bar.low)
                seed_close = bar.close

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
        prev_month_pos = month_pos

        seed_dir_edge = (
            (seed_high if seed_dir == 1 else seed_low) if seed_locked else None
        )
        seed25 = seed50 = seed68 = None
        if seed_locked and seed_range is not None and seed_dir_edge is not None:
            seed25 = seed_dir_edge - Decimal(seed_dir) * seed_range * Decimal("0.25")
            seed50 = seed_dir_edge - Decimal(seed_dir) * seed_range * Decimal("0.50")
            seed68 = seed_dir_edge - Decimal(seed_dir) * seed_range * Decimal("0.68")

        # Seed break / reload (month 1, completed H1 closes = prev_close)
        if seed_locked and month_pos == 1 and prev_close is not None:
            if not seed_break_triggered and seed_dir_edge is not None:
                if (seed_dir == 1 and prev_close > seed_dir_edge) or (
                    seed_dir == -1 and prev_close < seed_dir_edge
                ):
                    seed_break_triggered = True
            if seed_break_triggered and not seed_reload_triggered and seed25 is not None and seed50 is not None:
                if seed_dir == 1:
                    visited = bar.low <= seed25 and bar.high >= seed50
                else:
                    visited = bar.high >= seed25 and bar.low <= seed50
                seed_reload_visited = seed_reload_visited or visited
                if seed_reload_visited:
                    recovered25 = (
                        prev_close > seed25 if seed_dir == 1 else prev_close < seed25
                    )
                    if recovered25:
                        seed_reload_triggered = True

        # M3 continuation (completed H1 close beyond the full-M1 edge)
        if m1_locked and month_pos == 3 and not m3_continuation_triggered and prev_close is not None:
            m1_edge = (m1_high if m1_dir == 1 else m1_low)
            if m1_edge is not None:
                if (m1_dir == 1 and prev_close > m1_edge) or (
                    m1_dir == -1 and prev_close < m1_edge
                ):
                    m3_continuation_triggered = True

        # H1 acceptance ladder beyond rekey nodes (opposite M1 direction)
        if m1_locked and m1_range is not None and prev_close is not None:
            m1_edge = (m1_high if m1_dir == 1 else m1_low)
            if m1_edge is not None:
                for pct in ("68", "80", "100", "120", "132"):
                    level = _level_pct(m1_edge, m1_range, m1_dir, pct)
                    beyond = (
                        prev_close <= level if m1_dir == 1 else prev_close >= level
                    )
                    acc[pct] = acc[pct] + 1 if beyond else 0

        prev_close = bar.close

    # finalize the last asian session
    if asian_date is not None and asian_high is not None and asian_low is not None:
        asian_sessions.append((asian_date, asian_high, asian_low))
    # finalize the last weekly bucket
    if current_week is not None and week_hi is not None and week_lo is not None:
        weeks[current_week]["week_hi"] = week_hi
        weeks[current_week]["week_lo"] = week_lo

    # ------------------------------------------------------------------ L1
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

    l1: dict[str, Any]
    if asian_sessions:
        session_date, ar_hi, ar_lo = asian_sessions[-1]
        ar = ar_hi - ar_lo
        l1_tier = (
            1
            if ar <= L1_T1_MAX
            else 2
            if ar <= L1_T2_MAX
            else 3
            if ar <= L1_T3_MAX
            else 0
        )
        recent_ranges = [hi - lo for _d, hi, lo in asian_sessions[-L1_REL_LOOKBACK:]]
        ar_normal = _median(recent_ranges)
        ar_relative = (ar / ar_normal) if ar_normal and ar_normal > 0 else None
        if ar_relative is None:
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
        if l1_tier == 0:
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
        add_level("L1.ASIAN_HIGH", "L1", "Asian High", ar_hi, "range")
        add_level("L1.ASIAN_MID", "L1", "Asian Mid", ar_mid, "pivot")
        add_level("L1.ASIAN_LOW", "L1", "Asian Low", ar_lo, "range")
        add_level("L1.ASIAN_UP32", "L1", "Asian +32%", ar_up132, "extension")
        add_level("L1.ASIAN_DN32", "L1", "Asian -32%", ar_dn132, "extension")
        l1 = {
            "status": "AVAILABLE",
            "session_date": session_date.isoformat(),
            "asian_range": {
                "high": _fmt(ar_hi),
                "low": _fmt(ar_lo),
                "mid": _fmt(ar_mid),
                "size": _fmt(ar),
            },
            "tier": f"L1-T{l1_tier}" if l1_tier else "NO-GO",
            "tier_thresholds": {
                "T1_max": str(L1_T1_MAX),
                "T2_max": str(L1_T2_MAX),
                "T3_max": str(L1_T3_MAX),
            },
            "relative_state": relative_state,
            "relative_ratio": _fmt(ar_relative) if ar_relative is not None else None,
            "relative_lookback_median": _fmt(ar_normal),
            "relative_lookback_sessions": min(len(asian_sessions), L1_REL_LOOKBACK),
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
            "research_status": "FROZEN_INTERFACE_TIERS / thresholds from Pine source; not a trade signal",
        }
    else:
        l1 = {
            "status": "UNAVAILABLE",
            "reason": "NO_ASIAN_SESSION_IN_WINDOW",
            "research_status": "FROZEN_INTERFACE_TIERS",
        }

    # ------------------------------------------------------------------ L2
    completed_weeks = [w for w in week_order if w != (current_week or week_order[-1])]
    prior_ranges: list[Decimal] = []
    for w_key in completed_weeks[-L2_NORMAL_LOOKBACK:]:
        info = weeks.get(w_key)
        if info and info["week_hi"] > info["week_lo"]:
            prior_ranges.append(info["week_hi"] - info["week_lo"])
    normal_week = _median(prior_ranges)
    cur_week_key = current_week or week_order[-1]
    cur_week = weeks[cur_week_key]
    mr = mr_locked.get(cur_week_key)
    monday_bar_list = [b for b in week_bars[cur_week_key] if _in_monday_range(b.open_time.astimezone(NY))]
    mr_source = mr if mr is not None else (
        (
            max(b.high for b in monday_bar_list),
            min(b.low for b in monday_bar_list),
        )
        if monday_bar_list
        else None
    )
    printed_week = cur_week["week_hi"] - cur_week["week_lo"]
    weekly_consumption = (
        printed_week / normal_week if normal_week and normal_week > 0 else None
    )
    if weekly_consumption is None:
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

    mr_hi = mr_lo = mr_size = mr_mid = None
    l2_tier = 0
    if mr_source is not None:
        mr_hi, mr_lo = mr_source
        mr_size = mr_hi - mr_lo
        mr_mid = (mr_hi + mr_lo) / Decimal(2)
        l2_tier = (
            1
            if mr_size <= L2_T1_MAX
            else 2
            if mr_size <= L2_T2_MAX
            else 3
        )
    mr_up025 = mr_up050 = mr_up100 = mr_dn025 = mr_dn050 = mr_dn100 = None
    if mr_size is not None and mr_lo is not None and mr_hi is not None:
        mr_up025 = mr_hi + mr_size * Decimal("0.25")
        mr_up050 = mr_hi + mr_size * Decimal("0.50")
        mr_up100 = mr_hi + mr_size
        mr_dn025 = mr_lo - mr_size * Decimal("0.25")
        mr_dn050 = mr_lo - mr_size * Decimal("0.50")
        mr_dn100 = mr_lo - mr_size

    # Weekly OCC / opposite sweep / hit accounting after the MR lock.
    weekly_occ = False
    weekly_dir = 0
    weekly_opp_sweep = False
    for bar in week_bars[cur_week_key]:
        ny = bar.open_time.astimezone(NY)
        if ny.weekday() > 4 or mr_hi is None or mr_lo is None:
            continue
        if mr is None:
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
    tue_week_hi: Decimal | None = None
    tue_week_lo: Decimal | None = None
    for bar in week_bars[cur_week_key]:
        ny = bar.open_time.astimezone(NY)
        tue_week_hi = bar.high if tue_week_hi is None else max(tue_week_hi, bar.high)
        tue_week_lo = bar.low if tue_week_lo is None else min(tue_week_lo, bar.low)
        if ny.weekday() == 1 and ny.hour >= 15 and not tue_locked:
            printed = tue_week_hi - tue_week_lo
            consumption = printed / normal_week if normal_week and normal_week > 0 else None
            if consumption is None:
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

    tue_path_locked = tue_locked
    legacy_weekly = (
        "WAITING FOR MR"
        if mr_size is None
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
    )
    l2_action = (
        "WAIT FOR L1 ENTRY IN PATH DIRECTION"
        if tue_path_dir != 0
        else "STATE ACTIVE — EXECUTE WITH L1"
        if weekly_occ
        else "WAIT FOR OCC / TUE PATH LOCK"
    )

    add_level("L2.MR_HIGH", "L2", "Monday Range High", mr_hi, "range")
    add_level("L2.MR_MID", "L2", "Monday Range Mid", mr_mid, "pivot")
    add_level("L2.MR_LOW", "L2", "Monday Range Low", mr_lo, "range")
    add_level("L2.MR_UP025", "L2", "+0.25 MR", mr_up025, "target")
    add_level("L2.MR_UP050", "L2", "+0.50 MR", mr_up050, "target")
    add_level("L2.MR_DN025", "L2", "-0.25 MR", mr_dn025, "target")
    add_level("L2.MR_DN050", "L2", "-0.50 MR", mr_dn050, "target")

    l2 = {
        "status": "AVAILABLE" if mr_size is not None else "UNAVAILABLE",
        "week_start": cur_week_key.isoformat(),
        "monday_range": (
            {
                "high": _fmt(mr_hi),
                "low": _fmt(mr_lo),
                "mid": _fmt(mr_mid),
                "size": _fmt(mr_size),
                "locked": mr is not None,
            }
            if mr_size is not None
            else None
        ),
        "tier": f"W-T{l2_tier}" if l2_tier else None,
        "tier_thresholds": {"T1_max": str(L2_T1_MAX), "T2_max": str(L2_T2_MAX)},
        "normal_week_median": _fmt(normal_week),
        "normal_week_lookback_weeks": len(prior_ranges),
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
            "locked": tue_path_locked,
            "pace_at_lock": tue_pace_locked,
            "location_at_lock": tue_location_locked,
            "direction": "LONG PATH" if tue_path_dir == 1 else "SHORT PATH" if tue_path_dir == -1 else "NONE",
            "range_left_reference": _fmt(tue_range_left_ref) if tue_range_left_ref is not None else None,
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
    l3: dict[str, Any]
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
    if m1_locked and m1_range is not None and m1_edge is not None:
        for pct in ("25", "50", "68", "80", "100", "110", "120", "132", "168"):
            m1_levels[pct] = _level_pct(m1_edge, m1_range, m1_dir, pct)
        for mult in ("25", "50", "85"):
            m1_levels[f"-{mult}"] = _level_ext(
                m1_edge, m1_range, m1_dir, f"0.{mult}"
            )
    else:
        m1_levels = {}

    state_68_80 = acc["68"] >= 8 and acc["80"] < 8
    state_80_100 = acc["80"] >= 8 and acc["100"] < 8
    state_80_100_strong = acc["80"] >= 24 and acc["100"] < 8
    state_120_132 = acc["120"] >= 8 and acc["132"] < 8
    state_132_decision = acc["132"] >= 8

    current_month_pos = ((last_ny.month - 1) % 3) + 1
    close_now = last.close
    in_m2_reload = (
        current_month_pos == 2
        and m1_levels.get("25") is not None
        and m1_levels.get("50") is not None
        and min(m1_levels["25"], m1_levels["50"]) <= close_now <= max(m1_levels["25"], m1_levels["50"])
    )

    l3_setup = "BUILDING QUARTER"
    l3_status = "WAIT"
    l3_entry = "—"
    l3_invalid: Decimal | None = None
    l3_target_text = "—"
    l3_benchmark = "—"
    active_setup = "NONE"
    entry_rule = ""
    if current_month_pos == 1:
        if seed_reload_triggered:
            active_setup = "M1 SEED RELOAD"
            l3_status = "ACTIVE"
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
            l3_status = "ACTIVE"
            l3_entry = "H1 BEYOND SEED EDGE"
            l3_invalid = seed50
            l3_target_text = _fmt(seed_x25) or "—"
            l3_benchmark = "+0.25 = 80.3% | N76"
            entry_rule = (
                "Trigger: first H1 close beyond the D1-D3 directional edge. "
                "Primary invalidation: D1-D3 50% rekey. Primary target: +0.25x D1-D3. "
                "Research result 61/76 = 80.3% target-before-stop; runner +0.50x = 61.8% overall."
            )
        elif quarter_prior_locked:
            active_setup = "D2-D11 QUARTER PRIOR"
            l3_status = "BULL" if quarter_prior_dir == 1 else "BEAR"
            l3_entry = "CONTEXT ONLY"
            l3_target_text = "QUARTER DIRECTION PRIOR"
            l3_benchmark = "71.4% | N84"
            entry_rule = "D2 open to D11 close is a prior, not a deterministic destination law."
        elif seed_locked:
            active_setup = "D1-D3 M1 PATH SEED"
            l3_status = "BULL" if seed_dir == 1 else "BEAR"
            l3_entry = "WAIT FOR SEED BREAK"
            l3_benchmark = "PATH / FIRST-BREAK STATE"
        else:
            active_setup = "BUILDING QUARTER"
    elif m1_locked:
        if state_132_decision:
            active_setup = "132 DEEP DECISION"
            l3_status = "NO AUTO 168"
            l3_entry = "CONTEXT / WAIT"
            l3_invalid = m1_levels.get("120")
            l3_target_text = "168 NOT PROMOTED"
            l3_benchmark = "132→168 PARKED"
            entry_rule = "132 is a deep decision state; 168 requires additional evidence or context."
        elif state_120_132:
            active_setup = "120+8H → 132"
            l3_status = "PRIMARY"
            l3_entry = "120 ACCEPTED 8H"
            l3_invalid = m1_levels.get("100")
            l3_target_text = _fmt(m1_levels.get("132")) or "—"
            l3_benchmark = "96.0% | N25"
            entry_rule = "120 + 8h -> 132: 24/25 = 96.0%; invalidation 100%; target 132%."
        elif state_80_100_strong:
            active_setup = "80+24H → 100"
            l3_status = "STRONG PROMOTION"
            l3_entry = "80 ACCEPTED 24H"
            l3_invalid = m1_levels.get("68")
            l3_target_text = _fmt(m1_levels.get("100")) or "—"
            l3_benchmark = "~82.9%"
            entry_rule = "80 + 24h -> 100: ~82.9% progression strength; 8h is a progression warning, 24h is stronger."
        elif state_80_100:
            active_setup = "80+8H → 100"
            l3_status = "SECONDARY"
            l3_entry = "80 ACCEPTED 8H"
            l3_invalid = m1_levels.get("68")
            l3_target_text = _fmt(m1_levels.get("100")) or "—"
            l3_benchmark = "67.5% | N40"
            entry_rule = "80 + 8h -> 100: 27/40 = 67.5% (secondary); do not label 80+8h as an elite setup."
        elif state_68_80:
            active_setup = "68+8H → 80"
            l3_status = "PRIMARY"
            l3_entry = "68 ACCEPTED 8H"
            l3_invalid = m1_levels.get("50")
            l3_target_text = _fmt(m1_levels.get("80")) or "—"
            l3_benchmark = "87.5% | N48"
            entry_rule = "68 + 8h -> 80: 42/48 = 87.5%; invalidation reference 50%; target 80%."
        elif current_month_pos == 3 and m3_continuation_triggered:
            active_setup = "M3 RESOLUTION CONTINUATION"
            l3_status = "PRIMARY / ROLL RATE"
            l3_entry = "H1 BEYOND M1 EDGE"
            l3_invalid = m1_levels.get("25")
            l3_target_text = _fmt(m1_levels.get("-25")) or "—"
            l3_benchmark = "ROLLING N REQUIRED"
            entry_rule = "First H1 acceptance beyond the full-M1 directional edge during M3; display rolling hit rate and N."
        elif in_m2_reload:
            active_setup = "M2 NORMAL RELOAD AOI"
            l3_status = "CONTEXT ONLY"
            l3_entry = "WAIT FOR L1"
            l3_invalid = m1_levels.get("68")
            l3_target_text = "M1 EDGE / STATE DEPENDENT"
            l3_benchmark = "NO STANDALONE ENTRY"
            entry_rule = "M2 25-50% rekey is an AOI/state, not an automatic trade trigger; require L1 execution."
        else:
            active_setup = "M2 SHAPING" if current_month_pos == 2 else "M3 RESOLUTION"
            l3_status = "TRACK M1 GEOMETRY"
            l3_entry = "WAIT FOR PROMOTED STATE"
    l3_setup = active_setup

    add_level("L3.SEED_DIR_EDGE", "L3", "Seed Directional Edge", seed_dir_edge, "structure")
    add_level("L3.SEED_OPP_EDGE", "L3", "Seed Opposite Edge", seed_opp_edge, "structure")
    add_level("L3.SEED_25", "L3", "Seed 25%", seed25, "rekey")
    add_level("L3.SEED_50", "L3", "Seed 50%", seed50, "rekey")
    add_level("L3.SEED_68", "L3", "Seed 68%", seed68, "rekey")
    add_level("L3.SEED_X25", "L3", "Seed +0.25", seed_x25, "target")
    add_level("L3.SEED_X50", "L3", "Seed +0.50", seed_x50, "target")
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
    if m1_locked and m1_range is not None and quarter_open is not None:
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

    l3 = {
        "status": "AVAILABLE" if (seed_locked or m1_locked) else "BUILDING",
        "quarter": {
            "year": last_ny.year,
            "quarter": (last_ny.month - 1) // 3 + 1,
            "month_position": current_month_pos,
            "phase": {1: "M1 SEED / PATH", 2: "M2 SHAPING", 3: "M3 RESOLUTION"}[current_month_pos],
            "quarter_first_open": _fmt(quarter_open),
            "trading_days_in_m1_seen": q_trade_day,
        },
        "seed": {
            "status": "LOCKED" if seed_locked else "BUILDING",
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
            "break_triggered": seed_break_triggered,
            "reload_visited": seed_reload_visited,
            "reload_triggered": seed_reload_triggered,
        },
        "quarter_prior": {
            "status": "LOCKED" if quarter_prior_locked else "BUILDING",
            "window": "D2 open → D11 close",
            "d2_open": _fmt(d2_open),
            "direction": (
                "BULL" if quarter_prior_dir == 1 else "BEAR" if quarter_prior_dir == -1 else "—"
            ),
            "sample": "Full sample 60/84 = 71.4% (development ~70%, 2019+ ~74%)",
            "interpretation": "Prior, not a deterministic destination law.",
            "locked_on_trading_day": quarter_prior_locked_day if quarter_prior_locked else None,
        },
        "m1": {
            "status": "LOCKED" if m1_locked else "BUILDING",
            "high": _fmt(m1_high),
            "low": _fmt(m1_low),
            "range": _fmt(m1_range),
            "open": _fmt(m1_open),
            "close": _fmt(m1_close),
            "direction": "BULL" if m1_dir == 1 else "BEAR" if m1_dir == -1 else "—",
            "directional_edge": _fmt(m1_edge),
            "opposite_edge": _fmt(m1_opp_edge),
            "orientation": "0% = M1 directional extreme; 100% = opposite M1 extreme; negative = continuation; positive = rekey/pullback",
            "levels": {key: _fmt(value) for key, value in m1_levels.items()},
        },
        "quarter_projection": quarter_projection,
        "quarter_scale_context": quarter_scale_context,
        "acceptance": {
            "unit": "consecutive completed H1 closes beyond node",
            "counts": dict(acc),
            "hours_required": str(_PROMOTION_AGE_HOURS),
            "states": {
                "68+8h->80": {"active": state_68_80, "sample": "42/48 = 87.5%", "standing": "PROMOTED"},
                "80+8h->100": {"active": state_80_100, "sample": "27/40 = 67.5%", "standing": "SECONDARY"},
                "80+24h->100": {"active": state_80_100_strong, "sample": "~82.9%", "standing": "STRONGER PROMOTION"},
                "120+8h->132": {"active": state_120_132, "sample": "24/25 = 96.0%", "standing": "PRIMARY (small N)"},
                "132_decision": {"active": state_132_decision, "automatic_168": "NO", "standing": "PARKED"},
            },
        },
        "m3_continuation_triggered": m3_continuation_triggered,
        "m2_reload_aoi": in_m2_reload,
        "setup": l3_setup,
        "status_label": l3_status,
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

    return {
        "contract": GOLD_STRUCTURE_CONTRACT,
        "status": "AVAILABLE",
        "instrument_id": instrument_id,
        "provider": provider,
        "timeframe": timeframe,
        "clock": "America/New_York",
        "source_note": source_note
        or "Recorded Dukascopy BID H1 candles (SOURCE_SLICE) read from the durable observation store.",
        "evaluation_bar": {
            "open_time": _iso(last.open_time),
            "close": _fmt(last.close),
            "bars_in_window": len(bars),
            "first_bar": _iso(bars[0].open_time),
        },
        "layers": {"L1": l1, "L2": l2, "L3": l3},
        "levels": levels,
        "sources": [
            "corpus/models/xau/CEREBUS_XAU_FINAL_MODEL_FREEZE_V1.md",
            "corpus/indicators/xau/CEREBUS_XAU_L1_L2_L3_FINAL_V1.pine",
            "corpus/canonical/models/XAU_GAME_L1_L2_L3_MODEL_CARD_V1.md",
            "corpus/canonical/setups/XAU_QUARTER_ZONE_OPERATOR_CARD_V1.md",
        ],
        "limitations": list(_LIMITATIONS),
        "model_card": {
            "model_id": "XAU.GAME.L1_L2_L3.V1",
            "status": "CANONICAL_FROZEN_FAMILY",
            "doctrine": "L3 defines destination and scale. L2 defines opportunity and path. L1 defines execution.",
        },
    }


class GoldStructureService:
    """Read recorded H1 bars from the durable store and compute the structure."""

    def __init__(self, store: Any, *, instrument_id: str = "XAUUSD") -> None:
        self._store = store
        self._instrument_id = instrument_id

    def compute(self, *, lookback_days: int = 260, as_of: datetime | None = None) -> dict[str, Any]:
        end = as_of or datetime.now(timezone.utc)
        # A bar is usable only after it closed: end the window one H1 step early.
        end = end - (timedelta(hours=1) if as_of is not None else timedelta(0))
        start = end - timedelta(days=lookback_days)
        start_iso = start.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        end_iso = end.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
        records = ()
        if hasattr(self._store, "series_window"):
            records = self._store.series_window(
                self._instrument_id,
                "H1",
                start=start_iso,
                end=end_iso,
                limit=9000,
            )
        provider = records[-1].provider_id if records else None
        first = records[0].open_time if records else None
        last = records[-1].open_time if records else None
        result = compute_gold_structure(
            records,
            instrument_id=self._instrument_id,
            timeframe="H1",
            provider=provider,
            source_note=(
                f"Recorded Dukascopy BID H1 candles (SOURCE_SLICE); imported window "
                f"{first} .. {last}; evaluation bar {last}."
                if records
                else None
            ),
        )
        return result
