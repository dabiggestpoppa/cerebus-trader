"""Recorded historical bar reader for the connected application (BA-59/BA-60).

The durable observation store (migration 007) is the only place real
historical observations live.  This module exposes a *read-only* port over the
existing :class:`SqlObservationStore` so the governed market surface can serve
recorded historical bars without an in-memory copy of the whole archive and
without inventing a provider schema.

BA-60 makes provider selection explicit: recorded Dukascopy, broker and future
live observations are never silently combined.  When more than one provider
exists for a series, the caller must select one; when exactly one exists it is
selected deterministically.  Every query is also completed-by-cutoff: a bar is
visible only when its ``close_time`` is at or before the requested cutoff.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.forge.service.observation_store import ProviderSelectionRequired

__all__ = ["HistoricalBarHistory"]


def _iso(value: str) -> str:
    moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        moment = value
    else:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


class HistoricalBarHistory:
    """Bounded, provider-scoped reader over recorded durable observations."""

    def __init__(self, store: Any) -> None:
        self._store = store
        self._stats_cache: dict[str, tuple[dict[str, Any], ...]] = {}

    # -- coverage / provider inventory ------------------------------------

    def _stats_rows(self, instrument_id: str) -> tuple[dict[str, Any], ...]:
        # Provider inventory is read live from the store: a newly imported
        # provider must become visible to provider-selection checks without a
        # process restart, and a stale cache could hide a second provider.
        if not hasattr(self._store, "series_stats"):
            return ()
        return tuple(dict(row) for row in self._store.series_stats(instrument_id))

    def invalidate(self) -> None:
        self._stats_cache.clear()

    def timeframes(self, instrument_id: str) -> tuple[str, ...]:
        return tuple(sorted({str(row["timeframe"]) for row in self._stats_rows(instrument_id)}))

    def providers(
        self, instrument_id: str, timeframe: str | None = None
    ) -> tuple[dict[str, Any], ...]:
        """Provider/timeframe coverage rows without mixing providers."""

        rows = []
        for row in self._stats_rows(instrument_id):
            if timeframe is not None and str(row["timeframe"]) != timeframe:
                continue
            rows.append(
                {
                    "provider_id": str(row.get("provider_id") or row.get("provider") or ""),
                    "timeframe": str(row["timeframe"]),
                    "bars": int(row["bars"]),
                    "first_open": _iso(str(row["first_open"])),
                    "last_open": _iso(str(row["last_open"])),
                }
            )
        rows.sort(key=lambda item: (item["provider_id"], item["timeframe"]))
        return tuple(rows)

    def select_provider(
        self,
        instrument_id: str,
        timeframe: str,
        provider: str | None,
    ) -> str | None:
        rows = self.providers(instrument_id, timeframe)
        providers = tuple(sorted({row["provider_id"] for row in rows if row["provider_id"]}))
        if provider:
            return provider if provider in providers else None
        if len(providers) > 1:
            raise ProviderSelectionRequired(providers)
        return providers[0] if providers else None

    def summary(
        self, instrument_id: str, timeframe: str, *, provider: str | None = None
    ) -> dict[str, Any] | None:
        selected = self.select_provider(instrument_id, timeframe, provider)
        if selected is None:
            return None
        for row in self.providers(instrument_id, timeframe):
            if row["provider_id"] == selected:
                return {
                    "provider": selected,
                    "bars": row["bars"],
                    "first_open": row["first_open"],
                    "last_open": row["last_open"],
                }
        return None

    def latest(
        self, instrument_id: str, *, provider: str | None = None
    ) -> dict[str, Any] | None:
        """Most recent recorded bar across stored timeframes (one provider)."""

        candidates: list[dict[str, Any]] = []
        for row in self._stats_rows(instrument_id):
            provider_id = str(row.get("provider_id") or row.get("provider") or "")
            if provider is not None and provider_id != provider:
                continue
            timeframe = str(row["timeframe"])
            records = self._store.series_window(
                instrument_id, timeframe, limit=1, provider_id=provider_id
            )
            if records:
                candidates.append(self._summarise(records[-1]))
        if not candidates:
            return None
        return max(candidates, key=lambda item: str(item["close_time"]))

    # -- bars --------------------------------------------------------------

    def bars(
        self,
        instrument_id: str,
        timeframe: str,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 500,
        provider: str | None = None,
        as_of: datetime | None = None,
    ) -> tuple[dict[str, Any], ...]:
        selected = self.select_provider(instrument_id, timeframe, provider)
        if selected is None:
            return ()
        requested = max(1, int(limit))
        upper = as_of if as_of is not None else end
        rows = self._store.series_window(
            instrument_id,
            timeframe,
            start=_iso_dt(start),
            end=_iso_dt(upper),
            limit=min(requested + 8, 5000),
            provider_id=selected,
        )
        if upper is not None:
            cutoff = _parse(upper)
            rows = tuple(
                record
                for record in rows
                if _parse(record.close_time) <= cutoff
            )
        return tuple(self._summarise(row) for row in rows[-requested:])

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
