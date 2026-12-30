"""Deterministic XAUUSD trading-calendar and completeness primitives (BA-60).

The frozen Gold model is an H1 calculation whose session clock is
``America/New_York``.  BA-59 used wall-clock hour checks only, which cannot
prove that a session actually contained every expected bar.  This module
provides the canonical closure calendar and expected-slot enumeration used by
the data-integrity importer, the structure calculation and the coverage
manifest.

The session convention is the one observed on the recorded Dukascopy XAUUSD
archive and used by the Pine indicator:

* trading opens Sunday 18:00 NY and closes Friday 17:00 NY;
* Monday-Thursday there is a daily maintenance closure 17:00-18:00 NY;
* Friday closes at 17:00 NY for the weekend;
* recognized US market holidays are closures: Good Friday is closed all day,
  New Year's Day reopens at 18:00 NY, other weekday holidays close early at
  15:00 NY and reopen at 18:00 NY, and a Friday holiday closes at 13:00 NY
  for the weekend.

No threshold, trade rule or model parameter lives here.  These functions only
answer "was the market expected to be open at this UTC instant?" and enumerate
the H1 slots that therefore had to exist.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from typing import Iterable, Sequence
from zoneinfo import ZoneInfo

__all__ = [
    "NY",
    "UTC",
    "H1_DELTA",
    "MARKET_OPEN_DAYS",
    "closure_reason",
    "is_market_open_at",
    "expected_h1_slots",
    "expected_h1_slots_ny",
    "asian_session_date_for_bar",
    "in_asian_session",
    "in_monday_range",
    "monday_range_week_key",
    "ny_date",
    "holiday_kind",
    "expected_h1_slots_for_local_date",
    "expected_trading_days",
    "expected_asian_session_slots",
    "expected_monday_range_slots",
    "expected_quarter_seed_slots",
    "expected_quarter_prior_slots",
    "expected_month_slots",
    "missing_slots",
]

NY = ZoneInfo("America/New_York")
UTC = timezone.utc
H1_DELTA = timedelta(hours=1)
MARKET_OPEN_DAYS = frozenset({0, 1, 2, 3, 4})  # Monday..Friday (NY local)


def _easter(year: int) -> date:
    """Gregorian Easter Sunday (anonymous computus)."""

    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    if month == 12:
        last = date(year, 12, 31)
    else:
        last = date(year, month + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _observed(day: date) -> date:
    """NYSE/CME observed weekday for a fixed-date US holiday."""

    if day.weekday() == 5:  # Saturday -> Friday
        return day - timedelta(days=1)
    if day.weekday() == 6:  # Sunday -> Monday
        return day + timedelta(days=1)
    return day


@lru_cache(maxsize=64)
def _holiday_map(year: int) -> dict[date, str]:
    """Recognized US market holiday closures for one calendar year.

    Kinds:
      * ``closed``   - no XAUUSD session at all (Good Friday, Christmas Day)
      * ``new_year`` - closed until 18:00 NY (reopens 18:00 NY if not Friday)
      * ``early``    - open until 15:00 NY, closed 15:00-18:00 NY, reopens 18:00
      * ``early_fri``- open until 13:00 NY, then closed for the weekend
      * ``early_fri_15`` - open until 15:00 NY (day after Thanksgiving),
        then closed for the weekend
    """

    result: dict[date, str] = {}

    # New Year's Day (observed).  A Saturday observation falls on Dec 31 of
    # the previous year; that is handled when the previous year's map is built
    # below by adding Dec 31 explicitly.
    new_year = date(year, 1, 1)
    observed = _observed(new_year)
    if observed.year == year:
        result[observed] = "new_year" if observed.weekday() != 4 else "closed"

    result[_nth_weekday(year, 1, 0, 3)] = "early"  # MLK
    result[_nth_weekday(year, 2, 0, 3)] = "early"  # Presidents
    result[_easter(year) - timedelta(days=2)] = "closed"  # Good Friday
    result[_last_weekday(year, 5, 0)] = "early"  # Memorial
    if year >= 2022:
        junteenth = _observed(date(year, 6, 19))
        result[junteenth] = "early_fri" if junteenth.weekday() == 4 else "early"
    independence = _observed(date(year, 7, 4))
    result[independence] = "early_fri" if independence.weekday() == 4 else "early"
    result[_nth_weekday(year, 9, 0, 1)] = "early"  # Labor
    thanksgiving = _nth_weekday(year, 11, 3, 4)
    result[thanksgiving] = "early"  # Thanksgiving
    result[thanksgiving + timedelta(days=1)] = "early_fri_15"
    christmas = _observed(date(year, 12, 25))
    result[christmas] = "closed"

    # A next-year Saturday New Year's Day is observed on this year's Dec 31.
    if date(year + 1, 1, 1).weekday() == 5:
        result[date(year, 12, 31)] = "early_fri"
    return result


def holiday_kind(local_date: date) -> str | None:
    """Return the closure kind for a NY local date, or ``None`` for normal."""

    return _holiday_map(local_date.year).get(local_date)


def closure_reason(moment: datetime) -> str | None:
    """Why the market is closed at this UTC instant, or ``None`` if open."""

    if is_market_open_at(moment):
        return None
    local = moment.astimezone(NY)
    kind = holiday_kind(local.date())
    if kind is not None:
        return "holiday"
    weekday = local.weekday()
    clock = local.time()
    if weekday == 5 or weekday == 6:
        return "weekend"
    if weekday == 4 and clock >= time(17, 0):
        return "weekend"
    return "daily_break"


def is_market_open_at(moment: datetime) -> bool:
    """Was XAUUSD expected to be trading at this UTC instant?"""

    if moment.tzinfo is None:
        raise ValueError("moment must be timezone-aware")
    local = moment.astimezone(NY)
    local_date = local.date()
    weekday = local.weekday()
    clock = local.time()
    kind = holiday_kind(local_date)

    # Weekend structure first; Sunday evening opens the next trading week.
    if weekday == 5:
        return False
    if weekday == 6:
        if kind == "closed":
            return False
        return clock >= time(18, 0)

    if kind == "closed":
        return False
    if kind == "new_year":
        if weekday == 4:
            return False
        return clock >= time(18, 0)
    if kind == "early_fri":
        return clock < time(13, 0)
    if kind == "early_fri_15":
        return clock < time(15, 0)
    if kind == "early":
        if clock < time(15, 0):
            return True
        if clock < time(18, 0):
            return False
        return True

    # Normal Monday-Friday session.
    if weekday == 4:  # Friday: closes 17:00 NY for the weekend
        return clock < time(17, 0)
    # Monday-Thursday: open until 17:00, daily break 17:00-18:00.  If the
    # next local day is a full-day market closure (Good Friday / Christmas),
    # the Thursday evening reopen does not occur.
    if clock >= time(18, 0):
        next_kind = holiday_kind(local_date + timedelta(days=1))
        if next_kind == "closed":
            return False
        return True
    return clock < time(17, 0)


def _ensure_utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        raise ValueError("moment must be timezone-aware")
    return moment.astimezone(UTC)


def _ceil_hour(moment: datetime) -> datetime:
    moment = moment.astimezone(UTC)
    floor = moment.replace(minute=0, second=0, microsecond=0)
    if floor < moment:
        floor += timedelta(hours=1)
    return floor


def expected_h1_slots(start: datetime, end: datetime) -> tuple[datetime, ...]:
    """Sorted H1 bar-open UTC instants in [start, end) when market is open."""

    start_utc = _ensure_utc(start)
    end_utc = _ensure_utc(end)
    if end_utc <= start_utc:
        return ()
    cursor = _ceil_hour(start_utc)
    slots: list[datetime] = []
    while cursor < end_utc:
        if is_market_open_at(cursor):
            slots.append(cursor)
        cursor += timedelta(hours=1)
    return tuple(slots)


def _ny_datetime(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=NY)


def expected_h1_slots_ny(start_local: datetime, end_local: datetime) -> tuple[datetime, ...]:
    """Expected H1 UTC opens inside a NY-local [start, end) window."""

    if start_local.tzinfo is None:
        start_local = start_local.replace(tzinfo=NY)
    if end_local.tzinfo is None:
        end_local = end_local.replace(tzinfo=NY)
    return expected_h1_slots(start_local.astimezone(UTC), end_local.astimezone(UTC))


def ny_date(moment: datetime) -> date:
    return _ensure_utc(moment).astimezone(NY).date()


def in_asian_session(moment: datetime) -> bool:
    """True when the NY clock is inside the 19:00-03:00 Asian window."""

    local = _ensure_utc(moment).astimezone(NY)
    return local.hour >= 19 or local.hour < 3


def asian_session_date_for_bar(moment: datetime) -> date | None:
    """Date label of the Asian session containing this bar open, if any."""

    local = _ensure_utc(moment).astimezone(NY)
    if local.hour >= 19:
        return local.date() + timedelta(days=1)
    if local.hour < 3:
        return local.date()
    return None


def monday_range_week_key(moment: datetime) -> date:
    """Monday date (NY) of the Gold trading week that contains this bar."""

    local = _ensure_utc(moment).astimezone(NY)
    weekday = local.weekday()
    if weekday == 6:  # Sunday evening opens the next week
        return local.date() + timedelta(days=1)
    if weekday == 5:
        return local.date() + timedelta(days=2)
    return local.date() - timedelta(days=weekday)


def in_monday_range(moment: datetime) -> bool:
    """Pine ``inMondayRange``: Sunday >= 17:00 or Monday < 17:00 NY."""

    local = _ensure_utc(moment).astimezone(NY)
    return (local.weekday() == 6 and local.hour >= 17) or (
        local.weekday() == 0 and local.hour < 17
    )


def _local_midnight(day: date) -> datetime:
    return datetime.combine(day, time(0, 0), tzinfo=NY)


def expected_h1_slots_for_local_date(day: date) -> tuple[datetime, ...]:
    """Expected H1 bar opens whose NY local date equals ``day``."""

    start = _local_midnight(day).astimezone(UTC) - timedelta(hours=2)
    end = _local_midnight(day + timedelta(days=1)).astimezone(UTC) + timedelta(hours=2)
    return tuple(
        slot
        for slot in expected_h1_slots(start, end)
        if slot.astimezone(NY).date() == day
    )


def expected_trading_days(year: int, month: int) -> tuple[date, ...]:
    """NY weekdays in a month that contain at least one expected H1 slot."""

    days: list[date] = []
    cursor = date(year, month, 1)
    while cursor.month == month:
        if cursor.weekday() < 5 and expected_h1_slots_for_local_date(cursor):
            days.append(cursor)
        cursor += timedelta(days=1)
    return tuple(days)


def expected_asian_session_slots(session_date: date) -> tuple[datetime, ...]:
    """Expected H1 opens for the Asian session labelled ``session_date``."""

    start = _ny_datetime(session_date - timedelta(days=1), 19)
    end = _ny_datetime(session_date, 3)
    return expected_h1_slots_ny(start, end)


def expected_asian_session_m5_slots(session_date: date) -> tuple[datetime, ...]:
    """Expected M5 opens for the 19:00-03:00 NY Asian session labelled ``session_date``."""

    start = _ny_datetime(session_date - timedelta(days=1), 19)
    end = _ny_datetime(session_date, 3)
    start_utc = start.astimezone(UTC)
    end_utc = end.astimezone(UTC)
    slots: list[datetime] = []
    cursor = start_utc
    while cursor < end_utc:
        if is_market_open_at(cursor):
            slots.append(cursor)
        cursor += timedelta(minutes=5)
    return tuple(slots)


def expected_monday_range_slots(week_key: date) -> tuple[datetime, ...]:
    """Expected H1 opens for the Monday Range of a week (Sunday 17 -> Mon 17)."""

    start = _ny_datetime(week_key - timedelta(days=1), 17)
    end = _ny_datetime(week_key, 17)
    return expected_h1_slots_ny(start, end)


def expected_quarter_seed_slots(year: int, quarter: int) -> tuple[datetime, ...]:
    """Expected H1 opens for D1-D3 of the quarter's first month."""

    month = (quarter - 1) * 3 + 1
    days = expected_trading_days(year, month)
    slots: list[datetime] = []
    for day in days[:3]:
        slots.extend(expected_h1_slots_for_local_date(day))
    return tuple(sorted(slots))


def expected_quarter_prior_slots(year: int, quarter: int) -> tuple[datetime, ...]:
    """Expected H1 opens for D1-D11 of the quarter's first month."""

    month = (quarter - 1) * 3 + 1
    days = expected_trading_days(year, month)
    slots: list[datetime] = []
    for day in days[:11]:
        slots.extend(expected_h1_slots_for_local_date(day))
    return tuple(sorted(slots))


def expected_month_slots(year: int, month: int) -> tuple[datetime, ...]:
    """Expected H1 opens for every expected trading day of a month."""

    slots: list[datetime] = []
    for day in expected_trading_days(year, month):
        slots.extend(expected_h1_slots_for_local_date(day))
    return tuple(sorted(slots))


def missing_slots(
    expected: Iterable[datetime], present: Iterable[datetime]
) -> tuple[datetime, ...]:
    """Expected slots with no recorded bar open at the same UTC instant."""

    have = {slot.astimezone(UTC) for slot in present}
    return tuple(slot for slot in expected if slot.astimezone(UTC) not in have)
