"""Recorded historical bar reader for the connected application (BA-59).

The durable observation store (migration 007) is the only place real
historical observations live.  This module exposes a *read-only* port over the
existing :class:`SqlObservationStore` so the governed market surface can serve
recorded historical bars without an in-memory copy of the whole archive and
without inventing a provider schema.

Nothing here promotes recorded history to live data: every summary it returns
carries the recorded provider identity and ``SOURCE_SLICE`` provenance, and the
feed layer keeps ``data_source = RECORDED_REPLAY`` / ``provider_qualified =
False``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

__all__ = ["HistoricalBarHistory"]


def _iso(value: str) -> str:
    moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class HistoricalBarHistory:
    """Bounded reader over recorded observations in the durable store."""

    def __init__(self, store: Any) -> None:
        self._store = store
        self._stats_cache: dict[str, dict[str, dict[str, Any]]] = {}

    # -- queries -----------------------------------------------------------

    def _stats(self, instrument_id: str) -> dict[str, dict[str, Any]]:
        cached = self._stats_cache.get(instrument_id)
        if cached is not None:
            return cached
        if not hasattr(self._store, "series_stats"):
            return {}
        rows = self._store.series_stats(instrument_id)
        stats: dict[str, dict[str, Any]] = {}
        for row in rows:
            timeframe = str(row["timeframe"])
            stats[timeframe] = {
                "bars": int(row["bars"]),
                "first_open": str(row["first_open"]),
                "last_open": str(row["last_open"]),
            }
        self._stats_cache[instrument_id] = stats
        return stats

    def invalidate(self) -> None:
        self._stats_cache.clear()

    def timeframes(self, instrument_id: str) -> tuple[str, ...]:
        return tuple(sorted(self._stats(instrument_id)))

    def summary(self, instrument_id: str, timeframe: str) -> dict[str, Any] | None:
        entry = self._stats(instrument_id).get(timeframe)
        if entry is None:
            return None
        return {
            "bars": entry["bars"],
            "first_open": _iso(entry["first_open"]),
            "last_open": _iso(entry["last_open"]),
        }

    def latest(self, instrument_id: str) -> dict[str, Any] | None:
        """Most recent recorded bar across timeframes, preferring D1 then H1."""

        stats = self._stats(instrument_id)
        if not stats:
            return None
        preference = ("D1", "H1", "M1", "H4", "M5", "M15", "M30", "W1")
        ordered = [tf for tf in preference if tf in stats]
        ordered.extend(tf for tf in sorted(stats) if tf not in ordered)
        for timeframe in ordered:
            rows = self._store.series_window(instrument_id, timeframe, limit=1)
            if rows:
                return self._summarise(rows[-1])
        return None

    def bars(
        self,
        instrument_id: str,
        timeframe: str,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 500,
    ) -> tuple[dict[str, Any], ...]:
        rows = self._store.series_window(
            instrument_id,
            timeframe,
            start=_iso_dt(start),
            end=_iso_dt(end),
            limit=limit,
        )
        return tuple(self._summarise(row) for row in rows)

    @staticmethod
    def _summarise(record: Any) -> dict[str, Any]:
        provenance = (
            "SYNTHETIC_FIXTURE"
            if str(record.provider_id).strip().lower()
            in {"fake_alpha", "replay", "fixture", "deterministic_fixture", "synthetic"}
            else "SOURCE_SLICE"
        )
        return {
            "instrument_id": record.instrument_id,
            "timeframe": record.timeframe,
            "open_time": _iso(record.open_time),
            "close_time": _iso(record.close_time),
            "open": record.open_price,
            "high": record.high_price,
            "low": record.low_price,
            "close": record.close_price,
            "volume": record.volume,
            "provider": record.provider_id,
            "finality": record.finality,
            "source_timestamp": _iso(record.open_time),
            "provenance": provenance,
        }


def _iso_dt(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
