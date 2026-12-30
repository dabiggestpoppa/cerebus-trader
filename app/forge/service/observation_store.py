"""Durable market observation store (BA-55 §9).

Reuses the canonical III.1 ``Bar`` contract and the existing ingest registry; it
adds storage and retrieval, not market semantics.

Rules enforced here:

* one row per (instrument, provider, timeframe, open time, revision);
* an identical re-ingestion (same ``source_digest``) is a no-op;
* a different body for the same open time becomes the NEXT revision — an
  earlier observation is never overwritten;
* no future data: an observation whose open time is after the requested
  ``as_of`` cutoff is refused at write time and excluded at read time;
* no fixture-to-live promotion: a fixture/synthetic provider cannot be recorded
  as ``QUALIFIED_LIVE``;
* no unsupported instrument substitution: the instrument must exist in the
  canonical ingest registry.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Iterable, Protocol, Sequence, runtime_checkable

from app.forge.service.model_materialization import (
    DECLARED_PROVENANCE_CLASSES,
    PROVENANCE_QUALIFIED_LIVE,
)

__all__ = [
    "ObservationRecord",
    "IngestOutcome",
    "ObservationRejected",
    "ObservationStorePort",
    "InMemoryObservationStore",
    "SqlObservationStore",
    "ObservationStoreUnavailable",
    "ProviderSelectionRequired",
    "observation_identity",
    "record_from_bar",
    "SOURCE_APPLIED",
    "SOURCE_DEDUPLICATED",
    "SOURCE_REVISED",
]

SOURCE_APPLIED = "APPLIED"
SOURCE_DEDUPLICATED = "DEDUPLICATED"
SOURCE_REVISED = "REVISED"

_FIXTURE_PROVIDERS = frozenset(
    {"fake_alpha", "replay", "fixture", "deterministic_fixture", "synthetic"}
)


class ObservationRejected(RuntimeError):
    """A bounded refusal to store an observation."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


class ObservationStoreUnavailable(RuntimeError):
    """The durable observation store cannot serve reads/writes."""


class ProviderSelectionRequired(ValueError):
    """Multiple providers exist for a series and no provider was selected."""

    def __init__(self, providers: Sequence[str]) -> None:
        self.providers = tuple(sorted(providers))
        super().__init__(
            "multiple providers exist for this historical series; "
            f"select one explicitly: {', '.join(self.providers)}"
        )


@dataclass(frozen=True)
class ObservationRecord:
    """One normalized bar as stored."""

    observation_id: str
    instrument_id: str
    provider_id: str
    timeframe: str
    open_time: str
    close_time: str
    open_price: str
    high_price: str
    low_price: str
    close_price: str
    volume: str
    finality: str
    revision: int
    provenance_class: str
    source_identity: str
    source_digest: str
    quality_flags: tuple[str, ...] = ()
    observed_as_of: str = ""
    ingested_at: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "observation_id": self.observation_id,
            "instrument_id": self.instrument_id,
            "provider_id": self.provider_id,
            "timeframe": self.timeframe,
            "open_time": self.open_time,
            "close_time": self.close_time,
            "open": self.open_price,
            "high": self.high_price,
            "low": self.low_price,
            "close": self.close_price,
            "volume": self.volume,
            "finality": self.finality,
            "revision": self.revision,
            "provenance_class": self.provenance_class,
            "source_identity": self.source_identity,
            "source_digest": self.source_digest,
            "quality_flags": list(self.quality_flags),
            "observed_as_of": self.observed_as_of,
            "ingested_at": self.ingested_at,
        }


@dataclass(frozen=True)
class IngestOutcome:
    record: ObservationRecord
    outcome: str
    revision: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "observation_id": self.record.observation_id,
            "outcome": self.outcome,
            "revision": self.revision,
        }


def _iso(value: Any) -> str:
    if isinstance(value, datetime):
        moment = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return str(value or "")


def _decimal_text(value: Any) -> str:
    if isinstance(value, Decimal):
        return format(value, "f")
    if value is None:
        return "0"
    return str(value)


def bar_digest(bar: Any) -> str:
    """Content digest of one bar body (provider identity excluded)."""

    payload = {
        "instrument_id": bar.instrument_id,
        "timeframe": bar.timeframe,
        "open_time": _iso(bar.open_time),
        "close_time": _iso(bar.close_time),
        "open": _decimal_text(bar.open),
        "high": _decimal_text(bar.high),
        "low": _decimal_text(bar.low),
        "close": _decimal_text(bar.close),
        "volume": _decimal_text(bar.volume),
        "finality": getattr(bar.finality, "value", str(bar.finality)),
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def observation_identity(
    *, instrument_id: str, provider_id: str, timeframe: str, open_time: str, revision: int
) -> str:
    return f"{instrument_id}:{provider_id}:{timeframe}:{open_time}:r{int(revision)}"


def record_from_bar(
    bar: Any,
    *,
    provenance_class: str,
    revision: int = 1,
    observed_as_of: str = "",
    ingested_at: str | None = None,
    source_identity: str | None = None,
) -> ObservationRecord:
    """Build a storage record from a canonical ``Bar``, with guards."""

    if provenance_class not in DECLARED_PROVENANCE_CLASSES:
        raise ObservationRejected(
            "UNDECLARED_PROVENANCE_CLASS", f"unknown provenance class {provenance_class!r}"
        )
    provider = str(getattr(bar, "provider", "") or "")
    if provenance_class == PROVENANCE_QUALIFIED_LIVE and provider.strip().lower() in _FIXTURE_PROVIDERS:
        raise ObservationRejected(
            "FIXTURE_TO_LIVE_PROMOTION_FORBIDDEN",
            f"provider {provider!r} is a fixture source and cannot be recorded as qualified live",
        )
    try:
        from app.forge.market_data_ingest.registry import build_ingest_registry

        registry = build_ingest_registry()
    except Exception:
        # A registry that cannot be built is a configuration fault, not a
        # reason to substitute another instrument.
        raise ObservationRejected(
            "INGEST_REGISTRY_UNAVAILABLE", "canonical ingest registry is unavailable"
        ) from None
    try:
        instrument = registry.get(bar.instrument_id)
    except Exception:
        # Unknown alias: never fall back to a different instrument.
        raise ObservationRejected(
            "UNSUPPORTED_INSTRUMENT",
            f"instrument {bar.instrument_id!r} is not registered",
        ) from None
    if instrument is None:  # pragma: no cover - fails closed
        raise ObservationRejected(
            "UNSUPPORTED_INSTRUMENT",
            f"instrument {bar.instrument_id!r} is not registered",
        )

    opened = _iso(bar.open_time)
    return ObservationRecord(
        observation_id=observation_identity(
            instrument_id=bar.instrument_id,
            provider_id=provider,
            timeframe=bar.timeframe,
            open_time=opened,
            revision=revision,
        ),
        instrument_id=bar.instrument_id,
        provider_id=provider,
        timeframe=bar.timeframe,
        open_time=opened,
        close_time=_iso(bar.close_time),
        open_price=_decimal_text(bar.open),
        high_price=_decimal_text(bar.high),
        low_price=_decimal_text(bar.low),
        close_price=_decimal_text(bar.close),
        volume=_decimal_text(bar.volume),
        finality=str(getattr(bar.finality, "value", bar.finality)),
        revision=int(revision),
        provenance_class=provenance_class,
        source_identity=source_identity or provider,
        source_digest=bar_digest(bar),
        quality_flags=tuple(
            sorted(str(getattr(flag, "value", flag)) for flag in getattr(bar, "quality_flags", ()))
        ),
        observed_as_of=observed_as_of,
        ingested_at=ingested_at or _iso(datetime.now(timezone.utc)),
    )


def _opens_before(open_time: str, cutoff: str) -> bool:
    try:
        opened = datetime.fromisoformat(str(open_time).replace("Z", "+00:00"))
        limit = datetime.fromisoformat(str(cutoff).replace("Z", "+00:00"))
    except ValueError:
        return False
    if opened.tzinfo is None:
        opened = opened.replace(tzinfo=timezone.utc)
    if limit.tzinfo is None:
        limit = limit.replace(tzinfo=timezone.utc)
    return opened < limit


def _check_cutoff(record: ObservationRecord, as_of: str | None) -> None:
    if not as_of:
        return
    try:
        cutoff = datetime.fromisoformat(str(as_of).replace("Z", "+00:00"))
        opened = datetime.fromisoformat(record.open_time.replace("Z", "+00:00"))
    except ValueError:
        raise ObservationRejected("INVALID_CUTOFF", "cutoff is not an ISO-8601 timestamp") from None
    if cutoff.tzinfo is None:
        cutoff = cutoff.replace(tzinfo=timezone.utc)
    if opened.tzinfo is None:
        opened = opened.replace(tzinfo=timezone.utc)
    if opened >= cutoff:
        raise ObservationRejected(
            "FUTURE_OBSERVATION",
            "observation opens at or after the authorized cutoff (future data)",
        )


@runtime_checkable
class ObservationStorePort(Protocol):
    def ingest(self, record: ObservationRecord, *, as_of: str | None = None) -> IngestOutcome: ...

    def series(
        self,
        *,
        instrument_id: str,
        timeframe: str,
        until: str | None = None,
        limit: int = 500,
    ) -> tuple[ObservationRecord, ...]: ...

    def count(self, *, instrument_id: str | None = None) -> int: ...


@dataclass
class InMemoryObservationStore:
    """Reference double with identical rules."""

    _by_series: dict[tuple[str, str, str, str], list[ObservationRecord]] = field(
        default_factory=dict
    )

    def ingest(self, record: ObservationRecord, *, as_of: str | None = None) -> IngestOutcome:
        _check_cutoff(record, as_of)
        key = (
            record.instrument_id,
            record.provider_id,
            record.timeframe,
            record.open_time,
        )
        revisions = self._by_series.setdefault(key, [])
        for existing in revisions:
            if existing.source_digest == record.source_digest:
                return IngestOutcome(existing, SOURCE_DEDUPLICATED, existing.revision)
        next_revision = max((item.revision for item in revisions), default=0) + 1
        if revisions:
            replaced = ObservationRecord(
                **{
                    **record.__dict__,
                    "revision": next_revision,
                    "observation_id": observation_identity(
                        instrument_id=record.instrument_id,
                        provider_id=record.provider_id,
                        timeframe=record.timeframe,
                        open_time=record.open_time,
                        revision=next_revision,
                    ),
                }
            )
            revisions.append(replaced)
            return IngestOutcome(replaced, SOURCE_REVISED, next_revision)
        revisions.append(record)
        return IngestOutcome(record, SOURCE_APPLIED, record.revision)

    def series(
        self,
        *,
        instrument_id: str,
        timeframe: str,
        until: str | None = None,
        limit: int = 500,
    ) -> tuple[ObservationRecord, ...]:
        selected: list[ObservationRecord] = []
        for (instrument, _provider, frame, _open), revisions in self._by_series.items():
            if instrument != instrument_id or frame != timeframe:
                continue
            latest = max(revisions, key=lambda item: item.revision)
            if until and not _opens_before(latest.open_time, until):
                continue
            selected.append(latest)
        selected.sort(key=lambda item: (item.open_time, item.observation_id))
        return tuple(selected[-int(limit) :]) if limit > 0 else ()

    def count(self, *, instrument_id: str | None = None) -> int:
        total = 0
        for (instrument, _provider, _frame, _open), revisions in self._by_series.items():
            if instrument_id and instrument != instrument_id:
                continue
            total += len(revisions)
        return total

    # -- BA-60 provider-scoped historical reads (in-memory parity) ---------

    def provider_stats(
        self,
        instrument_id: str,
        *,
        timeframe: str | None = None,
    ) -> tuple[dict[str, Any], ...]:
        grouped: dict[tuple[str, str], list[ObservationRecord]] = {}
        for (instrument, provider, frame, _open), revisions in self._by_series.items():
            if instrument != instrument_id:
                continue
            if timeframe is not None and frame != timeframe:
                continue
            latest = max(revisions, key=lambda item: item.revision)
            grouped.setdefault((provider, frame), []).append(latest)
        rows = []
        for (provider, frame), records in sorted(grouped.items()):
            opens = sorted(record.open_time for record in records)
            rows.append(
                {
                    "provider_id": provider,
                    "timeframe": frame,
                    "bars": len(records),
                    "first_open": opens[0],
                    "last_open": opens[-1],
                }
            )
        return tuple(rows)

    def series_stats(self, instrument_id: str) -> tuple[dict[str, Any], ...]:
        return tuple(dict(row) for row in self.provider_stats(instrument_id))

    def series_window(
        self,
        instrument_id: str,
        timeframe: str,
        *,
        start: str | None = None,
        end: str | None = None,
        limit: int = 500,
        provider_id: str | None = None,
    ) -> tuple[ObservationRecord, ...]:
        candidates = [
            key
            for key in self._by_series
            if key[0] == instrument_id and key[2] == timeframe
        ]
        providers = tuple(sorted({key[1] for key in candidates}))
        if provider_id is None:
            if len(providers) > 1:
                raise ProviderSelectionRequired(providers)
            selected_provider = providers[0] if providers else None
        else:
            selected_provider = provider_id
            if provider_id not in providers:
                return ()
        selected: list[ObservationRecord] = []
        for (instrument, provider, frame, _open), revisions in self._by_series.items():
            if instrument != instrument_id or frame != timeframe:
                continue
            if provider != selected_provider:
                continue
            latest = max(revisions, key=lambda item: item.revision)
            if start and latest.open_time < start:
                continue
            if end and latest.open_time >= end:
                continue
            selected.append(latest)
        selected.sort(key=lambda item: item.open_time)
        bound = max(1, int(limit))
        return tuple(selected[-bound:])


class SqlObservationStore:
    """Durable observation store over one injected SQLAlchemy connection.

    All access is guarded by an optional re-entrant lock so concurrent
    request threads cannot interleave on the shared connection.
    """

    def __init__(
        self,
        connection: Any,
        *,
        lock: Any | None = None,
    ) -> None:
        self._connection = connection
        self._lock = lock

    def _execute(self, statement: str, params: dict[str, Any] | None = None) -> Any:
        from sqlalchemy import text

        if self._lock is not None:
            self._lock.acquire()
        try:
            return self._connection.execute(text(statement), params or {})
        except Exception as exc:
            raise ObservationStoreUnavailable(
                f"observation store unavailable ({type(exc).__name__}); "
                "apply migration 007_market_observations"
            ) from None
        finally:
            if self._lock is not None:
                self._lock.release()

    def _commit(self) -> None:
        """A stored observation is durable before ingestion reports success."""

        if self._lock is not None:
            self._lock.acquire()
        try:
            if getattr(self._connection, "in_transaction", True):
                self._connection.commit()
        except Exception as exc:
            if self._lock is not None:
                self._lock.release()
            raise ObservationStoreUnavailable(type(exc).__name__) from None
        finally:
            if self._lock is not None:
                self._lock.release()

    def ingest(self, record: ObservationRecord, *, as_of: str | None = None) -> IngestOutcome:
        _check_cutoff(record, as_of)
        rows = self._execute(
            "SELECT observation_id, revision, source_digest"
            " FROM forge_market_observations"
            " WHERE instrument_id = :instrument AND provider_id = :provider"
            " AND timeframe = :timeframe AND open_time = :open_time"
            " ORDER BY revision ASC",
            {
                "instrument": record.instrument_id,
                "provider": record.provider_id,
                "timeframe": record.timeframe,
                "open_time": record.open_time,
            },
        ).fetchall()
        for row in rows:
            if str(row[2]) == record.source_digest:
                stored = self._fetch(str(row[0]))
                if stored is not None:
                    return IngestOutcome(stored, SOURCE_DEDUPLICATED, int(row[1]))
        revision = (max(int(row[1]) for row in rows) if rows else 0) + 1
        stored_record = ObservationRecord(
            **{
                **record.__dict__,
                "revision": revision,
                "observation_id": observation_identity(
                    instrument_id=record.instrument_id,
                    provider_id=record.provider_id,
                    timeframe=record.timeframe,
                    open_time=record.open_time,
                    revision=revision,
                ),
            }
        )
        self._execute(
            "INSERT INTO forge_market_observations (observation_id, instrument_id,"
            " provider_id, timeframe, open_time, close_time, open_price,"
            " high_price, low_price, close_price, volume, finality, revision,"
            " provenance_class, source_identity, source_digest,"
            " quality_flags_json, observed_as_of, ingested_at)"
            " VALUES (:oid, :instrument, :provider, :timeframe, :open_time,"
            " :close_time, :open, :high, :low, :close, :volume, :finality,"
            " :revision, :pclass, :source_identity, :digest, :flags,"
            " :observed_as_of, :ingested_at)",
            {
                "oid": stored_record.observation_id,
                "instrument": stored_record.instrument_id,
                "provider": stored_record.provider_id,
                "timeframe": stored_record.timeframe,
                "open_time": stored_record.open_time,
                "close_time": stored_record.close_time,
                "open": stored_record.open_price,
                "high": stored_record.high_price,
                "low": stored_record.low_price,
                "close": stored_record.close_price,
                "volume": stored_record.volume,
                "finality": stored_record.finality,
                "revision": stored_record.revision,
                "pclass": stored_record.provenance_class,
                "source_identity": stored_record.source_identity,
                "digest": stored_record.source_digest,
                "flags": json.dumps(list(stored_record.quality_flags)),
                "observed_as_of": stored_record.observed_as_of,
                "ingested_at": stored_record.ingested_at,
            },
        )
        self._commit()
        return IngestOutcome(
            stored_record,
            SOURCE_REVISED if rows else SOURCE_APPLIED,
            revision,
        )

    @staticmethod
    def _record(row: Any) -> ObservationRecord:
        flags: Iterable[Any]
        try:
            flags = json.loads(row[16] or "[]")
        except (TypeError, ValueError):
            flags = []
        return ObservationRecord(
            observation_id=row[0],
            instrument_id=row[1],
            provider_id=row[2],
            timeframe=row[3],
            open_time=row[4],
            close_time=row[5],
            open_price=row[6],
            high_price=row[7],
            low_price=row[8],
            close_price=row[9],
            volume=row[10],
            finality=row[11],
            revision=int(row[12]),
            provenance_class=row[13],
            source_identity=row[14],
            source_digest=str(row[15]),
            quality_flags=tuple(str(flag) for flag in flags),
            observed_as_of=row[17],
            ingested_at=row[18],
        )

    _COLUMNS = (
        "observation_id, instrument_id, provider_id, timeframe, open_time,"
        " close_time, open_price, high_price, low_price, close_price, volume,"
        " finality, revision, provenance_class, source_identity, source_digest,"
        " quality_flags_json, observed_as_of, ingested_at"
    )

    def _fetch(self, observation_id: str) -> ObservationRecord | None:
        rows = self._execute(
            f"SELECT {self._COLUMNS} FROM forge_market_observations"
            " WHERE observation_id = :oid",
            {"oid": observation_id},
        ).fetchall()
        return self._record(rows[0]) if rows else None

    def series(
        self,
        *,
        instrument_id: str,
        timeframe: str,
        until: str | None = None,
        limit: int = 500,
    ) -> tuple[ObservationRecord, ...]:
        params: dict[str, Any] = {"instrument": instrument_id, "timeframe": timeframe}
        clause = ""
        if until:
            clause = " AND open_time < :until"
            params["until"] = until
        rows = self._execute(
            f"SELECT {self._COLUMNS} FROM forge_market_observations"
            " WHERE instrument_id = :instrument AND timeframe = :timeframe"
            + clause
            + " ORDER BY open_time DESC, revision DESC",
            params,
        ).fetchall()
        # One row per open time (the newest revision), deterministic order.
        seen: set[str] = set()
        selected: list[ObservationRecord] = []
        for row in rows:
            record = self._record(row)
            if record.open_time in seen:
                continue
            seen.add(record.open_time)
            selected.append(record)
        selected.sort(key=lambda item: item.open_time)
        bound = int(limit) if limit and int(limit) > 0 else 500
        return tuple(selected[-bound:])

    def count(self, *, instrument_id: str | None = None) -> int:
        if instrument_id:
            row = self._execute(
                "SELECT COUNT(*) FROM forge_market_observations"
                " WHERE instrument_id = :instrument",
                {"instrument": instrument_id},
            ).first()
        else:
            row = self._execute(
                "SELECT COUNT(*) FROM forge_market_observations"
            ).first()
        return int(row[0]) if row else 0

    # -- BA-60: provider-scoped historical reads and bulk import -----------

    def provider_stats(
        self,
        instrument_id: str,
        *,
        timeframe: str | None = None,
    ) -> tuple[dict[str, Any], ...]:
        """Coverage summary grouped by provider and timeframe (BA-60)."""

        params: dict[str, Any] = {"instrument": instrument_id}
        clause = ""
        if timeframe is not None:
            clause = " AND timeframe = :timeframe"
            params["timeframe"] = timeframe
        rows = self._execute(
            "SELECT provider_id, timeframe, COUNT(DISTINCT open_time),"
            " MIN(open_time), MAX(open_time) FROM forge_market_observations"
            " WHERE instrument_id = :instrument"
            + clause
            + " GROUP BY provider_id, timeframe ORDER BY provider_id, timeframe",
            params,
        ).fetchall()
        return tuple(
            {
                "provider_id": str(row[0]),
                "timeframe": str(row[1]),
                "bars": int(row[2]),
                "first_open": str(row[3]),
                "last_open": str(row[4]),
            }
            for row in rows
            if row[3] is not None
        )

    def series_window(
        self,
        instrument_id: str,
        timeframe: str,
        *,
        start: str | None = None,
        end: str | None = None,
        limit: int = 500,
        provider_id: str | None = None,
    ) -> tuple[ObservationRecord, ...]:
        """Newest revision per open time for ONE provider inside a window.

        Provider selection is mandatory when more than one provider has
        observations for the series; a provider-independent read never mixes
        Dukascopy, broker or future live rows.  When exactly one provider is
        present it is selected deterministically.
        """

        limit = max(1, int(limit))
        stats = self.provider_stats(instrument_id, timeframe=timeframe)
        providers = tuple(sorted({row["provider_id"] for row in stats}))
        if provider_id is None:
            if len(providers) > 1:
                raise ProviderSelectionRequired(providers)
            selected_provider = providers[0] if providers else None
        else:
            selected_provider = provider_id
            if selected_provider not in providers:
                return ()
        if selected_provider is None:
            return ()
        params: dict[str, Any] = {
            "instrument": instrument_id,
            "timeframe": timeframe,
            "provider": selected_provider,
            "bound": limit * 8,
        }
        clauses = ""
        if start:
            clauses += " AND open_time >= :start"
            params["start"] = start
        if end:
            clauses += " AND open_time < :end"
            params["end"] = end
        rows = self._execute(
            f"SELECT {self._COLUMNS} FROM forge_market_observations"
            " WHERE instrument_id = :instrument AND timeframe = :timeframe"
            " AND provider_id = :provider"
            + clauses
            + " ORDER BY open_time DESC, revision DESC LIMIT :bound",
            params,
        ).fetchall()
        seen: set[str] = set()
        selected: list[ObservationRecord] = []
        for row in rows:
            record = self._record(row)
            if record.open_time in seen:
                continue
            seen.add(record.open_time)
            selected.append(record)
        selected.sort(key=lambda item: item.open_time)
        return tuple(selected[-limit:])

    def series_stats(self, instrument_id: str) -> tuple[dict[str, Any], ...]:
        """Per-provider/timeframe coverage summary for one instrument."""

        return self.provider_stats(instrument_id)

    def ingest_many(
        self,
        records: Iterable[ObservationRecord],
        *,
        as_of: str | None = None,
        chunk_size: int = 1000,
    ) -> dict[str, int]:
        """Bulk import with the same identity, dedupe and revision rules.

        Identical content is deduplicated; a different body at the same open
        time becomes the next revision.  Rows are inserted in bounded chunks
        and each chunk is committed before the next one starts, so a partial
        import stays resumable and never reports success for an unwritten row.
        """

        applied = 0
        deduplicated = 0
        revised = 0
        pending: list[ObservationRecord] = []

        def flush() -> None:
            nonlocal applied, deduplicated, revised
            if not pending:
                return
            # Existing identity state for the touched series windows.
            keys = sorted({(r.instrument_id, r.provider_id, r.timeframe) for r in pending})
            existing: dict[tuple[str, str, str, str], tuple[int, set[str]]] = {}
            for instrument_id, provider_id, timeframe in keys:
                opens = sorted(
                    r.open_time
                    for r in pending
                    if (r.instrument_id, r.provider_id, r.timeframe)
                    == (instrument_id, provider_id, timeframe)
                )
                rows = self._execute(
                    "SELECT timeframe, open_time, revision, source_digest"
                    " FROM forge_market_observations"
                    " WHERE instrument_id = :instrument AND provider_id = :provider"
                    " AND timeframe = :timeframe AND open_time >= :lo"
                    " AND open_time <= :hi",
                    {
                        "instrument": instrument_id,
                        "provider": provider_id,
                        "timeframe": timeframe,
                        "lo": opens[0],
                        "hi": opens[-1],
                    },
                ).fetchall()
                for row in rows:
                    key = (instrument_id, provider_id, str(row[0]), str(row[1]))
                    revision, digests = existing.get(key, (0, set()))
                    digests.add(str(row[3]))
                    existing[key] = (max(revision, int(row[2])), digests)
            inserts: list[dict[str, Any]] = []
            for record in pending:
                key = (
                    record.instrument_id,
                    record.provider_id,
                    record.timeframe,
                    record.open_time,
                )
                revision, digests = existing.get(key, (0, set()))
                if record.source_digest in digests:
                    deduplicated += 1
                    continue
                next_revision = revision + 1
                stored = record
                if next_revision != record.revision:
                    stored = ObservationRecord(
                        **{
                            **record.__dict__,
                            "revision": next_revision,
                            "observation_id": observation_identity(
                                instrument_id=record.instrument_id,
                                provider_id=record.provider_id,
                                timeframe=record.timeframe,
                                open_time=record.open_time,
                                revision=next_revision,
                            ),
                        }
                    )
                if revision == 0:
                    applied += 1
                else:
                    revised += 1
                digests.add(stored.source_digest)
                existing[key] = (next_revision, digests)
                inserts.append(
                    {
                        "oid": stored.observation_id,
                        "instrument": stored.instrument_id,
                        "provider": stored.provider_id,
                        "timeframe": stored.timeframe,
                        "open_time": stored.open_time,
                        "close_time": stored.close_time,
                        "open": stored.open_price,
                        "high": stored.high_price,
                        "low": stored.low_price,
                        "close": stored.close_price,
                        "volume": stored.volume,
                        "finality": stored.finality,
                        "revision": stored.revision,
                        "pclass": stored.provenance_class,
                        "source_identity": stored.source_identity,
                        "digest": stored.source_digest,
                        "flags": json.dumps(list(stored.quality_flags)),
                        "observed_as_of": stored.observed_as_of,
                        "ingested_at": stored.ingested_at,
                    }
                )
            if inserts:
                from sqlalchemy import text

                statement = text(
                    "INSERT INTO forge_market_observations (observation_id,"
                    " instrument_id, provider_id, timeframe, open_time, close_time,"
                    " open_price, high_price, low_price, close_price, volume,"
                    " finality, revision, provenance_class, source_identity,"
                    " source_digest, quality_flags_json, observed_as_of, ingested_at)"
                    " VALUES (:oid, :instrument, :provider, :timeframe, :open_time,"
                    " :close_time, :open, :high, :low, :close, :volume, :finality,"
                    " :revision, :pclass, :source_identity, :digest, :flags,"
                    " :observed_as_of, :ingested_at)"
                )
                if self._lock is not None:
                    self._lock.acquire()
                try:
                    self._connection.execute(statement, inserts)
                    if getattr(self._connection, "in_transaction", True):
                        self._connection.commit()
                except Exception as exc:
                    raise ObservationStoreUnavailable(
                        f"bulk observation insert failed ({type(exc).__name__})"
                    ) from None
                finally:
                    if self._lock is not None:
                        self._lock.release()
            pending.clear()

        for record in records:
            _check_cutoff(record, as_of)
            pending.append(record)
            if len(pending) >= max(1, int(chunk_size)):
                flush()
        flush()
        return {
            "applied": applied,
            "deduplicated": deduplicated,
            "revised": revised,
            "total": applied + deduplicated + revised,
        }
