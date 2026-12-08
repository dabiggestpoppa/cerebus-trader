"""Offline replay provider (BA-54 §3B).

The connected application must be able to run with **no** provider credential
and **no** network access, and it must say so.  This adapter serves a bounded,
deterministic candle window from memory.  Every candle it returns is labelled
``SYNTHETIC_FIXTURE`` provenance, so downstream qualification can never mistake
it for a live observation.

The provider id is the III.1 scripted schema id ``fake_alpha``: reusing an
existing normalization schema means the replay path exercises the *same*
``normalize_feed`` code as a live provider would, and no new schema is invented.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Mapping, Sequence

from app.forge.market_data.bars import ProvenanceKind
from app.forge.market_data_ingest.contract import (
    CandlePage,
    CandleRequest,
    ProviderCapabilities,
    RawCandle,
)

__all__ = ["REPLAY_PROVIDER_ID", "ReplayProvider", "synthetic_series"]

REPLAY_PROVIDER_ID = "fake_alpha"

_TF_MINUTES = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}

#: Anchor prices for the deterministic replay series.  These are fixture
#: values, not market prices, and are never presented as current prices.
_ANCHORS: Mapping[str, Decimal] = {
    "XAUUSD": Decimal("2650.00"),
    "EURUSD": Decimal("1.08500"),
    "BTCUSD": Decimal("64000.00"),
    "USDJPY": Decimal("151.000"),
    "AUDJPY": Decimal("98.000"),
    "EURJPY": Decimal("164.000"),
}

#: Native price precision per instrument, so the fixture series satisfies the
#: III.1 precision contract instead of being rescaled by the kernel.
_PRECISION: Mapping[str, str] = {
    "XAUUSD": "0.01",
    "EURUSD": "0.00001",
    "BTCUSD": "0.01",
    "USDJPY": "0.001",
    "AUDJPY": "0.001",
    "EURJPY": "0.001",
}


def synthetic_series(
    instrument_id: str,
    timeframe: str,
    start: datetime,
    end: datetime,
    *,
    limit: int = 500,
    seed: int = 7,
) -> tuple[RawCandle, ...]:
    """A deterministic, gap-free candle series for one bounded window.

    The series is a fixed pseudo-random walk: identical arguments always
    produce identical candles, and no argument can pull the series outside the
    requested window.
    """

    anchor = _ANCHORS.get(instrument_id)
    if anchor is None:
        return ()
    minutes = _TF_MINUTES.get(timeframe)
    if minutes is None:
        return ()

    step = timedelta(minutes=minutes)
    cursor = start.astimezone(timezone.utc).replace(second=0, microsecond=0)
    # Align the cursor up to the timeframe boundary.
    if cursor.minute % minutes:
        cursor = cursor.replace(minute=cursor.minute - cursor.minute % minutes) + step

    quantum = Decimal(_PRECISION[instrument_id])
    price = anchor.quantize(quantum)
    value = seed
    candles: list[RawCandle] = []
    while cursor + step <= end.astimezone(timezone.utc) and len(candles) < limit:
        value = (value * 1103515245 + 12345) % 2147483648
        drift = ((Decimal(value % 200) - Decimal(100)) / Decimal(10000)).quantize(
            quantum
        )
        open_price = price
        close_price = (price + drift).quantize(quantum)
        high = (
            max(open_price, close_price)
            + (Decimal(value % 37) / Decimal(10000))
        ).quantize(quantum)
        low = (
            min(open_price, close_price)
            - (Decimal(value % 41) / Decimal(10000))
        ).quantize(quantum)
        close_time = cursor + step
        candles.append(
            RawCandle(
                provider_id=REPLAY_PROVIDER_ID,
                source_symbol=instrument_id,
                instrument_id=instrument_id,
                timeframe=timeframe,
                open_time=cursor,
                close_time=close_time,
                open=open_price,
                high=high,
                low=low,
                close=close_price,
                volume=Decimal("1000"),
                # The provider timestamp of a bar is its open time; the close
                # is derived from the timeframe, never from the vendor stamp.
                source_timestamp=cursor,
                # Explicit: this is fixture content, never a live observation.
                # III.1 forbids a synthetic fixture from carrying an evidence
                # reference, so none is set here.
                clock_id="America/New_York",
                provenance=ProvenanceKind.SYNTHETIC_FIXTURE,
            )
        )
        price = close_price
        cursor = close_time
    return tuple(candles)


@dataclass
class ReplayProvider:
    """In-memory provider adapter.  It opens no socket."""

    provider_id: str = REPLAY_PROVIDER_ID
    instruments: frozenset[str] = frozenset(_ANCHORS)
    timeframes: frozenset[str] = frozenset({"M5", "H1"})
    seed: int = 7
    calls: list[CandleRequest] = field(default_factory=list)

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider_id=self.provider_id,
            instruments=self.instruments,
            timeframes=self.timeframes,
            historical=True,
            streaming=False,
            revision_support=False,
            finality_signal=True,
            max_page_size=500,
            notes=(
                "offline replay only: every candle is SYNTHETIC_FIXTURE "
                "provenance and can never satisfy live-feed qualification",
            ),
        )

    def fetch(self, request: CandleRequest) -> CandlePage:
        self.calls.append(request)
        candles = synthetic_series(
            request.instrument_id,
            request.timeframe,
            request.start,
            request.end,
            limit=request.limit,
            seed=self.seed,
        )
        return CandlePage(candles=candles, next_cursor=None, exhausted=True)


def build_replay_provider(
    instruments: Sequence[str] | None = None, *, seed: int = 7
) -> ReplayProvider:
    """A replay provider restricted to the instruments it actually covers."""

    if instruments is None:
        return ReplayProvider(seed=seed)
    return ReplayProvider(instruments=frozenset(instruments), seed=seed)
