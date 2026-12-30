"""Deterministic H1 fixtures for BA-60 Gold parity tests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Callable, Iterable

from app.forge.service.gold_calendar import H1_DELTA, expected_h1_slots

UTC = timezone.utc


@dataclass(frozen=True)
class Record:
    provider_id: str
    timeframe: str
    open_time: datetime
    close_time: datetime
    open_price: str
    high_price: str
    low_price: str
    close_price: str


def flat_record(
    slot: datetime,
    low: str | Decimal,
    high: str | Decimal,
    *,
    provider: str = "dukascopy",
    timeframe: str = "H1",
    open_: str | Decimal | None = None,
    close: str | Decimal | None = None,
) -> Record:
    low_d = Decimal(str(low))
    high_d = Decimal(str(high))
    if low_d > high_d:
        low_d, high_d = high_d, low_d
    mid = ((low_d + high_d) / Decimal(2)).quantize(Decimal("0.01"))
    open_d = Decimal(str(open_)).quantize(Decimal("0.01")) if open_ is not None else mid
    close_d = Decimal(str(close)).quantize(Decimal("0.01")) if close is not None else mid
    open_d = min(max(open_d, low_d), high_d)
    close_d = min(max(close_d, low_d), high_d)
    return Record(
        provider_id=provider,
        timeframe=timeframe,
        open_time=slot.astimezone(UTC),
        close_time=(slot + H1_DELTA).astimezone(UTC),
        open_price=format(open_d, "f"),
        high_price=format(high_d, "f"),
        low_price=format(low_d, "f"),
        close_price=format(close_d, "f"),
    )


def make_series(
    start: datetime,
    end: datetime,
    *,
    slot_fn: Callable[[datetime], tuple[object, object, object | None, object | None]] | None = None,
    default_low: str = "4300.00",
    default_high: str = "4310.00",
    drop: Iterable[datetime] = (),
    provider: str = "dukascopy",
) -> list[Record]:
    """Build complete expected H1 records over [start, end).

    ``slot_fn(slot)`` returns ``(low, high, open, close)``; omitted values
    default to the flat default range.  Expected market-open slots only, so
    the synthetic series is calendar-complete by construction unless ``drop``
    removes a slot.
    """

    dropped = {moment.astimezone(UTC) for moment in drop}
    records: list[Record] = []
    for slot in expected_h1_slots(start, end):
        if slot in dropped:
            continue
        if slot_fn is None:
            low, high, open_, close = default_low, default_high, None, None
        else:
            low, high, open_, close = slot_fn(slot)
        records.append(
            flat_record(
                slot,
                low,
                high,
                provider=provider,
                open_=open_,
                close=close,
            )
        )
    return records


def cutoff(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(UTC)


def structure_at(
    records: list[Record],
    when: str | datetime,
    *,
    provider: str = "dukascopy",
    available_providers: tuple[str, ...] | None = None,
):
    from app.forge.service.gold_structure import compute_gold_structure

    moment = cutoff(when) if isinstance(when, str) else when.astimezone(UTC)
    return compute_gold_structure(
        records,
        cutoff=moment,
        provider=provider,
        available_providers=available_providers or (provider,),
    )
