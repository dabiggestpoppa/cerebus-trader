"""Historical Gold data integrity: MT5 M5 validation, aggregation, coverage.

BA-60 Phase 1.  This module is deterministic and performs no I/O except when a
CLI passes a file path to :func:`validate_mt5_csv_file`.  It provides:

* strict broker M5 CSV validation (timestamp convention, OHLC consistency,
  duplicates, source identity, dataset hashes);
* deterministic M5 -> H1 / H4 / D1 aggregation of complete buckets only
  (M1 can never be produced from M5);
* a coverage manifest builder that separates actual contiguous coverage,
  expected market closures and unexpected gaps.

No raw data is written by this module and no retrieved bar is fabricated.
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.forge.service.gold_calendar import (
    H1_DELTA,
    NY,
    closure_reason,
    expected_h1_slots,
    is_market_open_at,
)

__all__ = [
    "HistoryBar",
    "BrokerClock",
    "MT5ValidationError",
    "MT5ArchiveReport",
    "AggregationError",
    "AggregationResult",
    "parse_broker_clock",
    "parse_mt5_csv_text",
    "validate_mt5_csv_file",
    "reconcile_mt5_reports",
    "ReconciliationResult",
    "aggregate_m5",
    "build_coverage_manifest",
    "quantize_xau",
    "TIMEFRAME_DELTAS",
    "MT5_PROVIDER_ID",
    "MT5_SOURCE_SYMBOL",
]

MT5_PROVIDER_ID = "mt5_xauusd_pro"
MT5_SOURCE_SYMBOL = "XAUUSD.PRO"
QUANTUM = Decimal("0.01")

TIMEFRAME_DELTAS: dict[str, timedelta] = {
    "M1": timedelta(minutes=1),
    "M5": timedelta(minutes=5),
    "H1": timedelta(hours=1),
    "H4": timedelta(hours=4),
    "D1": timedelta(days=1),
}

_UTC = timezone.utc


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        raise ValueError("a timezone-aware datetime is required")
    return moment.astimezone(_UTC)


def _iso(moment: datetime) -> str:
    return _utc(moment).isoformat().replace("+00:00", "Z")


def quantize_xau(value: Decimal) -> Decimal:
    return value.quantize(QUANTUM, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class HistoryBar:
    """One validated UTC bar used by history integrity and aggregation."""

    open_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal = Decimal("0")
    tick_volume: Decimal | None = None
    value_volume: Decimal | None = None
    spread: Decimal | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "open_time", _utc(self.open_time))
        for name in ("open", "high", "low", "close"):
            value = getattr(self, name)
            if not isinstance(value, Decimal):
                object.__setattr__(self, name, Decimal(str(value)))
            if not getattr(self, name).is_finite() or getattr(self, name) <= 0:
                raise ValueError(f"{name} must be a positive finite price")
        if not isinstance(self.volume, Decimal):
            object.__setattr__(self, "volume", Decimal(str(self.volume)))

    def close_time(self, timeframe: str) -> datetime:
        return self.open_time + TIMEFRAME_DELTAS[timeframe]


class MT5ValidationError(ValueError):
    """Typed validation refusal raised before any import can happen."""

    def __init__(self, code: str, detail: str, *, errors: Sequence[str] = ()) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.errors = tuple(errors)


class AggregationError(ValueError):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


CLOCK_PROVENANCE_DECLARED = "DECLARED_CONVENTION"
CLOCK_PROVENANCE_INFERRED = "INFERRED_ALIGNMENT"
CLOCK_PROVENANCE_CONFIRMED = "BROKER_CONFIRMED"
CLOCK_PROVENANCES = frozenset(
    {CLOCK_PROVENANCE_DECLARED, CLOCK_PROVENANCE_INFERRED, CLOCK_PROVENANCE_CONFIRMED}
)


@dataclass(frozen=True)
class BrokerClock:
    """Declared broker server clock convention for naive MT5 timestamps.

    ``ny_plus`` implements the calendar-checked broker convention
    ``broker wall time = America/New_York wall time + offset``.  Subtracting
    the offset first and then interpreting the result in America/New_York
    handles US DST transitions in both directions.  The alignment provenance
    is kept separate: an inferred alignment (from calendar checks) is never
    reported as broker-confirmed provenance.
    """

    identifier: str
    tz: Any = None
    ny_plus: timedelta | None = None
    alignment_provenance: str = CLOCK_PROVENANCE_DECLARED
    broker_confirmed: bool = False

    def to_utc(self, naive: datetime) -> datetime:
        if naive.tzinfo is not None:
            raise ValueError("MT5 CSV timestamps must be naive broker-local values")
        if self.ny_plus is not None:
            ny_wall = naive - self.ny_plus
            return ny_wall.replace(tzinfo=NY).astimezone(_UTC)
        return naive.replace(tzinfo=self.tz).astimezone(_UTC)

    def with_provenance(self, provenance: str) -> "BrokerClock":
        if provenance not in CLOCK_PROVENANCES:
            raise MT5ValidationError(
                "BROKER_CLOCK_PROVENANCE_INVALID",
                f"unsupported clock alignment provenance {provenance!r}",
            )
        return replace(
            self,
            alignment_provenance=provenance,
            broker_confirmed=provenance == CLOCK_PROVENANCE_CONFIRMED,
        )


def parse_broker_clock(
    spec: str,
    *,
    provenance: str | None = None,
) -> BrokerClock:
    """Parse an IANA zone, a fixed offset, or ``America/New_York+07:00``.

    The New York plus-offset convention is marked ``INFERRED_ALIGNMENT`` by
    default; pass ``--broker-confirmed`` at import time only when the broker
    explicitly confirms the offset.
    """

    raw = (spec or "").strip()
    if not raw:
        raise MT5ValidationError(
            "BROKER_CLOCK_REQUIRED",
            "a broker clock convention (--broker-timezone) is required for naive MT5 timestamps",
        )
    ny_match = re.fullmatch(
        r"(?:America/New_York|NEW_YORK|NY)\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?",
        raw,
        re.IGNORECASE,
    )
    if ny_match:
        sign = 1 if ny_match.group(1) == "+" else -1
        hours = int(ny_match.group(2))
        minutes = int(ny_match.group(3) or 0)
        if hours > 14 or minutes >= 60:
            raise MT5ValidationError("BROKER_CLOCK_INVALID", f"offset out of range: {raw!r}")
        delta = sign * timedelta(hours=hours, minutes=minutes)
        identifier = f"America/New_York{ny_match.group(1)}{hours:02d}:{minutes:02d}"
        return BrokerClock(
            identifier,
            NY,
            ny_plus=delta,
            alignment_provenance=(
                provenance if provenance is not None else CLOCK_PROVENANCE_INFERRED
            ),
            broker_confirmed=provenance == CLOCK_PROVENANCE_CONFIRMED,
        )
    try:
        clock = BrokerClock(raw, ZoneInfo(raw))
        return clock.with_provenance(provenance) if provenance is not None else clock
    except (ZoneInfoNotFoundError, ValueError):
        pass
    match = re.fullmatch(r"(?:UTC|GMT)?\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?", raw, re.IGNORECASE)
    if not match:
        raise MT5ValidationError(
            "BROKER_CLOCK_INVALID",
            f"unrecognized broker clock {raw!r}; use an IANA zone, NY+7 or fixed offset such as UTC+3",
        )
    sign = 1 if match.group(1) == "+" else -1
    hours = int(match.group(2))
    minutes = int(match.group(3) or 0)
    if hours > 14 or minutes >= 60:
        raise MT5ValidationError("BROKER_CLOCK_INVALID", f"offset out of range: {raw!r}")
    offset = timezone(sign * timedelta(hours=hours, minutes=minutes))
    clock = BrokerClock(f"UTC{match.group(1)}{hours:02d}:{minutes:02d}", offset)
    return clock.with_provenance(provenance) if provenance is not None else clock


def _normalise_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.replace("\ufeff", "").lower())


def _detect_delimiter(header_line: str) -> str:
    for candidate in ("\t", ";", ","):
        if header_line.count(candidate) >= 4:
            return candidate
    return ","


def _parse_decimal(raw: Any, field_name: str) -> Decimal:
    text = str(raw if raw is not None else "").strip().replace(" ", "")
    if not text:
        raise ValueError(f"{field_name} is empty")
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise ValueError(f"{field_name} is not a decimal: {raw!r}") from None
    if not value.is_finite():
        raise ValueError(f"{field_name} is not finite")
    return value


def _parse_naive_datetime(text: str) -> datetime:
    cleaned = text.strip()
    if not cleaned:
        raise ValueError("timestamp is empty")
    if cleaned.endswith("Z") or re.search(r"[+-]\d{2}:?\d{2}$", cleaned):
        raise ValueError("timestamp carries a timezone; supply naive broker-local timestamps")
    cleaned = cleaned.replace("/", ".").replace("T", " ")
    formats = (
        "%Y.%m.%d %H:%M:%S",
        "%Y.%m.%d %H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y.%m.%d",
    )
    for fmt in formats:
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    raise ValueError(f"unrecognized broker timestamp: {text!r}")


def _parse_time_text(text: str) -> time:
    cleaned = text.strip()
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.strptime(cleaned, fmt).time()
        except ValueError:
            continue
    raise ValueError(f"unrecognized broker time: {text!r}")


def _raw_dataset_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _normalized_rows_digest(rows: Sequence[HistoryBar]) -> str:
    digest = hashlib.sha256()
    for bar in rows:
        payload = {
            "open_time": _iso(bar.open_time),
            "open": format(bar.open, "f"),
            "high": format(bar.high, "f"),
            "low": format(bar.low, "f"),
            "close": format(bar.close, "f"),
            "volume": format(bar.volume, "f"),
        }
        digest.update((json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode())
    return digest.hexdigest()


@dataclass(frozen=True)
class MT5ArchiveReport:
    provider_id: str
    instrument_id: str
    source_symbol: str
    timeframe: str
    source_identity: str
    source_file: str
    file_sha256: str
    normalized_dataset_sha256: str
    broker_clock: str
    broker_clock_verified: bool
    total_rows: int
    accepted_rows: int
    duplicate_rows_deduplicated: int
    first_utc: str | None
    last_utc: str | None
    validation: dict[str, Any]
    bars: tuple[HistoryBar, ...] = field(repr=False)
    broker_clock_provenance: str = CLOCK_PROVENANCE_DECLARED
    broker_clock_confirmed: bool = False

    def receipt(self) -> dict[str, Any]:
        return {
            "contract": "BA60_MT5_M5_VALIDATION_V1",
            "provider_id": self.provider_id,
            "instrument_id": self.instrument_id,
            "source_symbol": self.source_symbol,
            "timeframe": self.timeframe,
            "source_identity": self.source_identity,
            "source_file": self.source_file,
            "dataset_hashes": {
                "raw_file_sha256": self.file_sha256,
                "normalized_dataset_sha256": self.normalized_dataset_sha256,
            },
            "broker_clock": self.broker_clock,
            "broker_clock_verified": self.broker_clock_verified,
            "broker_clock_provenance": self.broker_clock_provenance,
            "broker_clock_confirmed": self.broker_clock_confirmed,
            "rows": {
                "total": self.total_rows,
                "accepted_unique": self.accepted_rows,
                "duplicate_rows_deduplicated": self.duplicate_rows_deduplicated,
            },
            "first_utc": self.first_utc,
            "last_utc": self.last_utc,
            "validation": self.validation,
        }


def parse_mt5_csv_text(
    text: str,
    *,
    broker_clock: BrokerClock,
    source_identity: str,
    source_symbol: str = MT5_SOURCE_SYMBOL,
    instrument_id: str = "XAUUSD",
) -> MT5ArchiveReport:
    """Parse and validate naive MT5 M5 CSV text without importing it."""

    if not source_identity or not source_identity.strip():
        raise MT5ValidationError(
            "SOURCE_IDENTITY_REQUIRED",
            "a non-empty source identity is required before import",
        )
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) < 2:
        raise MT5ValidationError("CSV_EMPTY", "MT5 CSV contains no data rows")
    delimiter = _detect_delimiter(lines[0])
    reader = csv.DictReader(lines, delimiter=delimiter)
    if not reader.fieldnames:
        raise MT5ValidationError("CSV_HEADER_MISSING", "MT5 CSV header row is missing")
    header_map = {_normalise_header(name): name for name in reader.fieldnames if name}
    required = ("open", "high", "low", "close")
    missing_headers = [name for name in required if name not in header_map]
    if missing_headers:
        raise MT5ValidationError(
            "CSV_COLUMNS_MISSING",
            f"MT5 CSV is missing required columns: {missing_headers}",
        )
    date_col = header_map.get("date")
    time_col = header_map.get("time")
    dt_col = header_map.get("datetime") or header_map.get("timestamp")
    if date_col is None and dt_col is None:
        raise MT5ValidationError(
            "CSV_COLUMNS_MISSING",
            "MT5 CSV needs Date+Time or a single datetime/timestamp column",
        )
    symbol_col = header_map.get("symbol") or header_map.get("ticker")
    volume_col = header_map.get("tickvol") or header_map.get("tickvolume") or header_map.get("volume")
    value_volume_col = header_map.get("vol")
    if value_volume_col is not None and value_volume_col == volume_col:
        value_volume_col = None
    spread_col = header_map.get("spread")

    errors: list[str] = []
    by_open: dict[datetime, HistoryBar] = {}
    raw_row_count = 0
    duplicates_identical = 0
    source_symbol_checked = False

    for line_number, row in enumerate(reader, start=2):
        raw_row_count += 1
        try:
            if symbol_col:
                symbol_value = str(row.get(symbol_col, "")).strip()
                if symbol_value.upper() != source_symbol.upper():
                    raise ValueError(
                        f"symbol {symbol_value!r} does not match expected {source_symbol!r}"
                    )
                source_symbol_checked = True
            if dt_col:
                naive = _parse_naive_datetime(str(row.get(dt_col, "")))
            else:
                date_text = str(row.get(date_col, "")).strip()
                time_text = str(row.get(time_col, "")).strip() if time_col else "00:00:00"
                naive = datetime.combine(
                    _parse_naive_datetime(date_text).date(),
                    _parse_time_text(time_text),
                )
            open_time = broker_clock.to_utc(naive)
            if open_time.minute % 5 != 0 or open_time.second != 0 or open_time.microsecond != 0:
                raise ValueError("M5 timestamp is not aligned to a 5-minute boundary")
            open_raw = _parse_decimal(row.get(header_map["open"]), "open")
            high_raw = _parse_decimal(row.get(header_map["high"]), "high")
            low_raw = _parse_decimal(row.get(header_map["low"]), "low")
            close_raw = _parse_decimal(row.get(header_map["close"]), "close")
            for name, value in (
                ("open", open_raw),
                ("high", high_raw),
                ("low", low_raw),
                ("close", close_raw),
            ):
                if value <= 0:
                    raise ValueError(f"{name} must be positive")
                if value != quantize_xau(value):
                    raise ValueError(f"{name} precision exceeds canonical 0.01")
            if high_raw < max(open_raw, close_raw, low_raw) or low_raw > min(
                open_raw, close_raw, high_raw
            ):
                raise ValueError("OHLC inconsistent: high/low do not bound open/close")
            volume = Decimal("0")
            tick_volume: Decimal | None = None
            if volume_col:
                raw_volume = str(row.get(volume_col, "")).strip()
                if raw_volume:
                    volume = _parse_decimal(raw_volume, "volume")
                    if volume < 0:
                        raise ValueError("volume must be non-negative")
                tick_volume = volume
            value_volume: Decimal | None = None
            if value_volume_col:
                raw_value = str(row.get(value_volume_col, "")).strip()
                if raw_value:
                    value_volume = _parse_decimal(raw_value, "value volume")
                    if value_volume < 0:
                        raise ValueError("value volume must be non-negative")
            spread: Decimal | None = None
            if spread_col:
                raw_spread = str(row.get(spread_col, "")).strip()
                if raw_spread:
                    spread = _parse_decimal(raw_spread, "spread")
                    if spread < 0:
                        raise ValueError("spread must be non-negative")
            bar = HistoryBar(
                open_time=open_time,
                open=quantize_xau(open_raw),
                high=quantize_xau(high_raw),
                low=quantize_xau(low_raw),
                close=quantize_xau(close_raw),
                volume=volume,
                tick_volume=tick_volume,
                value_volume=value_volume,
                spread=spread,
            )
        except Exception as exc:
            errors.append(f"line {line_number}: {exc}")
            if len(errors) >= 25:
                break
            continue

        existing = by_open.get(open_time)
        if existing is not None:
            if (
                existing.open == bar.open
                and existing.high == bar.high
                and existing.low == bar.low
                and existing.close == bar.close
                and existing.volume == bar.volume
                and existing.value_volume == bar.value_volume
                and existing.spread == bar.spread
            ):
                duplicates_identical += 1
                continue
            errors.append(
                f"line {line_number}: conflicting duplicate timestamp {_iso(open_time)}"
            )
            if len(errors) >= 25:
                break
            continue
        by_open[open_time] = bar

    if errors:
        raise MT5ValidationError(
            "MT5_VALIDATION_FAILED",
            f"MT5 archive failed validation with {len(errors)} error(s)",
            errors=errors,
        )
    bars = tuple(sorted(by_open.values(), key=lambda item: item.open_time))
    if not bars:
        raise MT5ValidationError("CSV_EMPTY", "MT5 CSV contains no valid rows")

    # -- timestamp convention validation against the canonical XAUUSD clock --
    convention_errors: list[str] = []
    for bar in bars:
        local_date = bar.open_time.astimezone(NY).date()
        # Holiday sessions can have source-specific early closes; the
        # convention check is strict on normal trading days.
        from app.forge.service.gold_calendar import holiday_kind

        if holiday_kind(local_date) is None and not is_market_open_at(bar.open_time):
            convention_errors.append(
                f"{_iso(bar.open_time)} falls inside a canonical non-holiday closure"
            )
            break
    closed_slots_between = 0
    if len(bars) >= 2:
        cursor = bars[0].open_time
        last = bars[-1].open_time
        while cursor <= last:
            local_date = cursor.astimezone(NY).date()
            from app.forge.service.gold_calendar import holiday_kind

            if holiday_kind(local_date) is None and not is_market_open_at(cursor):
                closed_slots_between += 1
            cursor += timedelta(minutes=5)
    if convention_errors:
        raise MT5ValidationError(
            "BROKER_CLOCK_CONVENTION_MISMATCH",
            "timestamps converted with the declared broker clock fall inside a market closure",
            errors=convention_errors,
        )
    if len(bars) < 2 or closed_slots_between == 0:
        raise MT5ValidationError(
            "BROKER_CLOCK_UNDERDETERMINED",
            "archive does not span a canonical daily/weekend closure; timestamp convention cannot be verified",
        )

    dataset_digest = _normalized_rows_digest(bars)
    validation = {
        "timestamp_naive_local": True,
        "broker_clock_applied": broker_clock.identifier,
        "broker_clock_provenance": broker_clock.alignment_provenance,
        "broker_clock_confirmed": broker_clock.broker_confirmed,
        "timestamp_convention_verified": True,
        "closed_slots_inside_span": closed_slots_between,
        "ohlc_consistent": True,
        "duplicates": {
            "identical_deduplicated": duplicates_identical,
            "conflicting": 0,
        },
        "precision": "0.01 canonical XAUUSD",
        "source_symbol_checked": source_symbol_checked,
    }
    return MT5ArchiveReport(
        provider_id=MT5_PROVIDER_ID,
        instrument_id=instrument_id,
        source_symbol=source_symbol,
        timeframe="M5",
        source_identity=source_identity.strip(),
        source_file="",
        file_sha256="",
        normalized_dataset_sha256=dataset_digest,
        broker_clock=broker_clock.identifier,
        broker_clock_verified=True,
        total_rows=raw_row_count,
        accepted_rows=len(bars),
        duplicate_rows_deduplicated=duplicates_identical,
        first_utc=_iso(bars[0].open_time),
        last_utc=_iso(bars[-1].open_time),
        validation=validation,
        bars=bars,
        broker_clock_provenance=broker_clock.alignment_provenance,
        broker_clock_confirmed=broker_clock.broker_confirmed,
    )


def validate_mt5_csv_file(
    path: str | Path,
    *,
    broker_clock: BrokerClock | str,
    source_identity: str,
    source_symbol: str = MT5_SOURCE_SYMBOL,
    instrument_id: str = "XAUUSD",
) -> MT5ArchiveReport:
    """Read an MT5 CSV archive outside Git and validate it fully."""

    file_path = Path(path)
    if not file_path.is_file():
        raise MT5ValidationError("SOURCE_FILE_MISSING", f"MT5 archive not found: {file_path}")
    data = file_path.read_bytes()
    if not data:
        raise MT5ValidationError("SOURCE_FILE_EMPTY", "MT5 archive is empty")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            text = data.decode("cp1252")
        except UnicodeDecodeError:
            raise MT5ValidationError(
                "SOURCE_ENCODING_UNSUPPORTED", "MT5 archive is neither UTF-8 nor CP1252"
            ) from None
    clock = broker_clock if isinstance(broker_clock, BrokerClock) else parse_broker_clock(broker_clock)
    report = parse_mt5_csv_text(
        text,
        broker_clock=clock,
        source_identity=source_identity,
        source_symbol=source_symbol,
        instrument_id=instrument_id,
    )
    raw_digest = _raw_dataset_sha256(data)
    return MT5ArchiveReport(
        **{
            **report.__dict__,
            "source_file": file_path.name,
            "file_sha256": raw_digest,
        }
    )


RECONCILIATION_POLICY = "QUARANTINE_CONFLICTING_TIMESTAMPS_V1"


@dataclass(frozen=True)
class ReconciliationResult:
    """Deterministic multi-archive reconciliation result.

 ``bars`` is the canonical price series; ``conflict_ledger`` preserves both
 source observations for every quarantined timestamp; ``summary`` is the
 serializable receipt.  Exact-identical overlaps are de-duplicated.  Any
 price or non-price disagreement between archives is quarantined rather than
 selecting one archive silently.
 """

    bars: tuple[HistoryBar, ...] = field(repr=False)
    conflict_ledger: tuple[dict[str, Any], ...] = ()
    summary: dict[str, Any] = field(default_factory=dict)
    canonical_dataset_sha256: str = ""


def _nonprice_signature(bar: HistoryBar) -> tuple[Any, ...]:
    return (bar.volume, bar.value_volume, bar.spread)


def _observation_payload(report: MT5ArchiveReport, bar: HistoryBar) -> dict[str, Any]:
    return {
        "source_identity": report.source_identity,
        "source_file": report.source_file,
        "file_sha256": report.file_sha256,
        "open_time_utc": _iso(bar.open_time),
        "open": format(bar.open, "f"),
        "high": format(bar.high, "f"),
        "low": format(bar.low, "f"),
        "close": format(bar.close, "f"),
        "tick_volume": format(bar.volume, "f"),
        "value_volume": format(bar.value_volume, "f") if bar.value_volume is not None else None,
        "spread": format(bar.spread, "f") if bar.spread is not None else None,
    }


def reconcile_mt5_reports(
    reports: Sequence[MT5ArchiveReport],
    *,
    policy: str = RECONCILIATION_POLICY,
) -> ReconciliationResult:
    """Reconcile validated MT5 archives without silent overwrite.

 Policy ``QUARANTINE_CONFLICTING_TIMESTAMPS_V1``:

 * a timestamp present in one archive is accepted;
 * a timestamp present in several archives with identical OHLC and identical
   non-price fields is de-duplicated (all source refs stay in the ledger
   metadata);
 * a timestamp with any OHLC or non-price disagreement is quarantined from
   the canonical series and both raw observations are retained in
   ``conflict_ledger``.  Resulting M5 gaps propagate through aggregation and
   coverage completeness checks.
 """

    if not reports:
        raise MT5ValidationError("RECONCILIATION_EMPTY", "at least one validated archive is required")
    if policy != RECONCILIATION_POLICY:
        raise MT5ValidationError("RECONCILIATION_POLICY_UNSUPPORTED", f"unsupported policy {policy!r}")
    instruments = {report.instrument_id for report in reports}
    symbols = {report.source_symbol.upper() for report in reports}
    if len(instruments) != 1 or len(symbols) != 1:
        raise MT5ValidationError(
            "RECONCILIATION_IDENTITY_MISMATCH",
            "archives must share one instrument and source symbol",
        )
    by_time: dict[datetime, list[tuple[MT5ArchiveReport, HistoryBar]]] = {}
    for report in reports:
        for bar in report.bars:
            by_time.setdefault(bar.open_time, []).append((report, bar))
    canonical: list[HistoryBar] = []
    ledger: list[dict[str, Any]] = []
    overlaps = 0
    identical_overlaps = 0
    ohlc_conflicts = 0
    nonprice_conflicts = 0
    quarantined = 0
    accepted_observations: list[dict[str, Any]] = []
    exact_sources: dict[str, list[dict[str, Any]]] = {}
    for open_time in sorted(by_time):
        observations = by_time[open_time]
        if len(observations) == 1:
            canonical.append(observations[0][1])
            continue
        overlaps += 1
        first = observations[0][1]
        price_equal = all(
            bar.open == first.open
            and bar.high == first.high
            and bar.low == first.low
            and bar.close == first.close
            for _, bar in observations[1:]
        )
        nonprice_equal = all(
            _nonprice_signature(bar) == _nonprice_signature(first)
            for _, bar in observations[1:]
        )
        if price_equal and nonprice_equal:
            identical_overlaps += 1
            canonical.append(first)
            exact_sources[_iso(open_time)] = [
                {
                    "source_identity": report.source_identity,
                    "source_file": report.source_file,
                    "file_sha256": report.file_sha256,
                }
                for report, _ in observations
            ]
            continue
        classification = "OHLC_CONFLICT" if not price_equal else "NON_PRICE_CONFLICT"
        if classification == "OHLC_CONFLICT":
            ohlc_conflicts += 1
        else:
            nonprice_conflicts += 1
        quarantined += 1
        ledger.append(
            {
                "open_time_utc": _iso(open_time),
                "classification": classification,
                "policy": policy,
                "quarantined": True,
                "observations": [
                    _observation_payload(report, bar) for report, bar in observations
                ],
            }
        )
    bars_tuple = tuple(canonical)
    digest = _normalized_rows_digest(bars_tuple)
    summary = {
        "contract": "BA601_MT5_RECONCILIATION_V1",
        "policy": policy,
        "provider_id": MT5_PROVIDER_ID,
        "instrument_id": next(iter(instruments)),
        "source_symbol": reports[0].source_symbol,
        "sources": [
            {
                "source_identity": report.source_identity,
                "source_file": report.source_file,
                "file_sha256": report.file_sha256,
                "normalized_dataset_sha256": report.normalized_dataset_sha256,
                "rows": report.total_rows,
                "accepted_unique": report.accepted_rows,
                "first_utc": report.first_utc,
                "last_utc": report.last_utc,
                "broker_clock": report.broker_clock,
                "broker_clock_provenance": report.broker_clock_provenance,
                "broker_clock_confirmed": report.broker_clock_confirmed,
                "broker_clock_verified": report.broker_clock_verified,
            }
            for report in reports
        ],
        "rows": {
            "sum_input_rows": sum(report.total_rows for report in reports),
            "unique_raw_timestamps": len(by_time),
            "overlapping_timestamps": overlaps,
            "exact_identical_overlaps_deduplicated": identical_overlaps,
            "ohlc_conflicts": ohlc_conflicts,
            "non_price_conflicts": nonprice_conflicts,
            "quarantined_conflicts": quarantined,
            "canonical_bars": len(bars_tuple),
        },
        "conflict_ledger": {
            "entries": len(ledger),
            "quarantined": quarantined,
            "timestamp_policy": "no archive wins; conflicting timestamp removed from canonical price series",
        },
        "canonical_dataset_sha256": digest,
        "exact_overlap_sources": exact_sources,
        "first_utc": _iso(bars_tuple[0].open_time) if bars_tuple else None,
        "last_utc": _iso(bars_tuple[-1].open_time) if bars_tuple else None,
    }
    return ReconciliationResult(
        bars=bars_tuple,
        conflict_ledger=tuple(ledger),
        summary=summary,
        canonical_dataset_sha256=digest,
    )


@dataclass(frozen=True)
class AggregationResult:
    source_timeframe: str
    target_timeframe: str
    bars: tuple[HistoryBar, ...]
    complete_buckets: int
    incomplete_buckets: tuple[dict[str, Any], ...]
    closure_buckets_skipped: int

    def payload(self) -> dict[str, Any]:
        return {
            "source_timeframe": self.source_timeframe,
            "target_timeframe": self.target_timeframe,
            "bars": len(self.bars),
            "complete_buckets": self.complete_buckets,
            "closure_buckets_skipped": self.closure_buckets_skipped,
            "incomplete_buckets": list(self.incomplete_buckets),
            "first_open": _iso(self.bars[0].open_time) if self.bars else None,
            "last_open": _iso(self.bars[-1].open_time) if self.bars else None,
        }


def _expected_subslots_5m(bucket_start: datetime, bucket_end: datetime) -> tuple[datetime, ...]:
    slots: list[datetime] = []
    cursor = bucket_start
    while cursor < bucket_end:
        if is_market_open_at(cursor):
            slots.append(cursor)
        cursor += timedelta(minutes=5)
    return tuple(slots)


def aggregate_m5(
    bars: Sequence[HistoryBar],
    target_timeframe: str,
) -> AggregationResult:
    """Deterministically aggregate M5 bars into complete H1/H4/D1 buckets.

    A bucket is emitted only when every canonical market-open M5 slot in the
    bucket is present.  Partially covered buckets are skipped and reported.
    Closure-only buckets emit nothing.  ``M1`` is explicitly refused: missing
    M1 candles are never manufactured from M5 observations.
    """

    if target_timeframe == "M1":
        raise AggregationError(
            "M1_FROM_M5_FORBIDDEN",
            "M1 cannot be manufactured from M5 observations; supply recorded M1 source data",
        )
    if target_timeframe not in {"H1", "H4", "D1"}:
        raise AggregationError(
            "UNSUPPORTED_AGGREGATION_TARGET",
            f"M5 can only be aggregated to H1/H4/D1; refused {target_timeframe!r}",
        )
    if not bars:
        raise AggregationError("NO_SOURCE_BARS", "no M5 bars supplied")
    ordered = sorted(bars, key=lambda b: b.open_time)
    seen: set[datetime] = set()
    for bar in ordered:
        if bar.open_time in seen:
            raise AggregationError("DUPLICATE_SOURCE_TIMESTAMP", _iso(bar.open_time))
        seen.add(bar.open_time)
        if bar.open_time.minute % 5 != 0 or bar.open_time.second != 0:
            raise AggregationError("MISALIGNED_SOURCE_TIMESTAMP", _iso(bar.open_time))
        if bar.high < max(bar.open, bar.close, bar.low) or bar.low > min(
            bar.open, bar.close, bar.high
        ):
            raise AggregationError("OHLC_INCONSISTENT", _iso(bar.open_time))

    step = TIMEFRAME_DELTAS[target_timeframe]
    epoch = datetime(1970, 1, 1, tzinfo=_UTC)
    buckets: dict[datetime, list[HistoryBar]] = {}
    for bar in ordered:
        seconds = int((bar.open_time - epoch).total_seconds())
        bucket_seconds = int(step.total_seconds())
        bucket_start = epoch + timedelta(seconds=seconds - (seconds % bucket_seconds))
        buckets.setdefault(bucket_start, []).append(bar)

    output: list[HistoryBar] = []
    incomplete: list[dict[str, Any]] = []
    complete_count = 0
    closure_skipped = 0
    for bucket_start in sorted(buckets):
        bucket_end = bucket_start + step
        rows = sorted(buckets[bucket_start], key=lambda b: b.open_time)
        expected = _expected_subslots_5m(bucket_start, bucket_end)
        if not expected:
            # Bucket entirely inside a closure.  If rows exist there, the
            # source itself violates the canonical schedule.
            extra = [b for b in rows if not is_market_open_at(b.open_time)]
            if extra:
                raise AggregationError(
                    "SOURCE_BARS_IN_CLOSURE",
                    f"bucket {_iso(bucket_start)} contains bars during a canonical closure",
                )
            closure_skipped += 1
            continue
        present = {b.open_time for b in rows}
        extra = sorted(present - set(expected))
        missing = [slot for slot in expected if slot not in present]
        if extra:
            raise AggregationError(
                "UNEXPECTED_M5_SLOTS",
                f"bucket {_iso(bucket_start)} contains non-canonical M5 slots",
            )
        if missing:
            incomplete.append(
                {
                    "bucket_start": _iso(bucket_start),
                    "bucket_end": _iso(bucket_end),
                    "expected_slots": len(expected),
                    "present_slots": len(present),
                    "missing_slots": len(missing),
                    "first_missing": _iso(missing[0]),
                    "last_missing": _iso(missing[-1]),
                }
            )
            continue
        output.append(
            HistoryBar(
                open_time=bucket_start,
                open=rows[0].open,
                high=max(b.high for b in rows),
                low=min(b.low for b in rows),
                close=rows[-1].close,
                volume=sum((b.volume for b in rows), Decimal("0")),
            )
        )
        complete_count += 1
    return AggregationResult(
        source_timeframe="M5",
        target_timeframe=target_timeframe,
        bars=tuple(output),
        complete_buckets=complete_count,
        incomplete_buckets=tuple(incomplete),
        closure_buckets_skipped=closure_skipped,
    )


def _expected_slots_for_manifest(
    timeframe: str, start: datetime, end: datetime
) -> tuple[datetime, ...]:
    if timeframe == "H1":
        return expected_h1_slots(start, end)
    if timeframe in {"M1", "M5"}:
        step = TIMEFRAME_DELTAS[timeframe]
        cursor = start
        # Align to the timeframe grid at or before start.
        seconds = int((cursor - datetime(1970, 1, 1, tzinfo=_UTC)).total_seconds())
        step_s = int(step.total_seconds())
        cursor = datetime(1970, 1, 1, tzinfo=_UTC) + timedelta(
            seconds=seconds - (seconds % step_s)
        )
        slots: list[datetime] = []
        while cursor < end:
            if is_market_open_at(cursor):
                slots.append(cursor)
            cursor += step
        return tuple(slots)
    if timeframe == "H4":
        step = timedelta(hours=4)
        cursor = start.replace(hour=(start.hour // 4) * 4, minute=0, second=0, microsecond=0)
        slots = []
        while cursor < end:
            # An H4 bucket is expected only when it has open market time.
            if any(
                is_market_open_at(cursor + timedelta(hours=h))
                for h in range(4)
            ):
                slots.append(cursor)
            cursor += step
        return tuple(slots)
    if timeframe == "D1":
        cursor_day = start.astimezone(_UTC).date()
        end_day = end.astimezone(_UTC).date()
        slots = []
        while cursor_day <= end_day:
            day_start = datetime.combine(cursor_day, time(0, 0), tzinfo=_UTC)
            if day_start >= end:
                break
            if any(
                is_market_open_at(day_start + timedelta(hours=h)) for h in range(24)
            ):
                slots.append(day_start)
            cursor_day += timedelta(days=1)
        return tuple(slots)
    raise AggregationError(
        "UNSUPPORTED_COVERAGE_TIMEFRAME", f"no coverage rules for {timeframe!r}"
    )


def _normalise_actual_open(bar: HistoryBar, timeframe: str) -> datetime:
    moment = bar.open_time.astimezone(_UTC)
    if timeframe == "D1":
        return datetime.combine(moment.date(), time(0, 0), tzinfo=_UTC)
    return moment


def build_coverage_manifest(
    bars: Sequence[HistoryBar],
    *,
    timeframe: str,
    provider_id: str,
    instrument_id: str = "XAUUSD",
    start: datetime | None = None,
    end: datetime | None = None,
    include_closure_intervals: bool = True,
) -> dict[str, Any]:
    """Build a deterministic coverage manifest for one provider/timeframe."""

    step = TIMEFRAME_DELTAS[timeframe]
    ordered = sorted(bars, key=lambda b: b.open_time)
    actual_by_open = {_normalise_actual_open(b, timeframe): b for b in ordered}
    if start is None:
        if not ordered:
            start = datetime(1970, 1, 1, tzinfo=_UTC)
        else:
            start = _normalise_actual_open(ordered[0], timeframe)
    if end is None:
        if not ordered:
            end = start
        else:
            end = _normalise_actual_open(ordered[-1], timeframe) + step
    start = start.astimezone(_UTC)
    end = end.astimezone(_UTC)
    expected = _expected_slots_for_manifest(timeframe, start, end)
    expected_set = set(expected)
    present_expected = [slot for slot in expected if slot in actual_by_open]
    missing_expected = [slot for slot in expected if slot not in actual_by_open]
    outside = sorted(open_time for open_time in actual_by_open if open_time not in expected_set)

    # Contiguous coverage blocks over expected slots.
    blocks: list[dict[str, Any]] = []
    current_start: datetime | None = None
    current_end: datetime | None = None
    current_count = 0
    previous: datetime | None = None
    for slot in present_expected:
        if previous is None or slot != previous + step:
            if current_start is not None and current_end is not None:
                blocks.append(
                    {
                        "start": _iso(current_start),
                        "end": _iso(current_end + step),
                        "bars": current_count,
                    }
                )
            current_start, current_end, current_count = slot, slot, 1
        else:
            current_end = slot
            current_count += 1
        previous = slot
    if current_start is not None and current_end is not None:
        blocks.append(
            {
                "start": _iso(current_start),
                "end": _iso(current_end + step),
                "bars": current_count,
            }
        )

    # Unexpected gaps: consecutive missing expected slots (no present slot
    # between them) grouped into intervals.
    gaps: list[dict[str, Any]] = []
    gap_start: datetime | None = None
    gap_last: datetime | None = None
    gap_count = 0
    for slot in expected:
        if slot in actual_by_open:
            if gap_start is not None and gap_last is not None:
                gaps.append(
                    {
                        "start": _iso(gap_start),
                        "end": _iso(gap_last + step),
                        "missing_slots": gap_count,
                    }
                )
            gap_start = gap_last = None
            gap_count = 0
        else:
            if gap_start is None:
                gap_start = slot
                gap_count = 1
            else:
                gap_count += 1
            gap_last = slot
    if gap_start is not None and gap_last is not None:
        gaps.append(
            {
                "start": _iso(gap_start),
                "end": _iso(gap_last + step),
                "missing_slots": gap_count,
            }
        )

    # Expected closure intervals over the requested span at the bar unit that
    # is meaningful for the timeframe (hour for H1, 5m for M5, minute for M1,
    # day for D1, 4h for H4).
    closure_step = {
        "M1": timedelta(minutes=1),
        "M5": timedelta(minutes=5),
        "H1": timedelta(hours=1),
        "H4": timedelta(hours=4),
        "D1": timedelta(days=1),
    }[timeframe]
    closures: list[dict[str, Any]] = []
    summary_counts: dict[str, int] = {}
    if include_closure_intervals:
        cursor = start
        # Align to UTC grid when the timeframe has sub-day units.
        if closure_step < timedelta(days=1):
            epoch = datetime(1970, 1, 1, tzinfo=_UTC)
            secs = int((cursor - epoch).total_seconds())
            unit = int(closure_step.total_seconds())
            cursor = epoch + timedelta(seconds=secs - (secs % unit))
        current_reason: str | None = None
        current_closure_start: datetime | None = None
        current_closure_end: datetime | None = None
        current_closure_units = 0

        def flush_closure() -> None:
            nonlocal current_reason, current_closure_start, current_closure_end, current_closure_units
            if current_reason is not None and current_closure_start is not None and current_closure_end is not None:
                closures.append(
                    {
                        "start": _iso(current_closure_start),
                        "end": _iso(current_closure_end),
                        "reason": current_reason,
                        "units": current_closure_units,
                    }
                )
            current_reason = None
            current_closure_start = None
            current_closure_end = None
            current_closure_units = 0

        while cursor < end:
            reason: str | None = None
            if timeframe == "D1":
                day_start = cursor
                if not any(
                    is_market_open_at(day_start + timedelta(hours=h)) for h in range(24)
                ):
                    local_mid = day_start.astimezone(NY)
                    reason = "weekend" if local_mid.weekday() >= 5 else "holiday"
            else:
                # A closure unit starts at cursor.  For D1/H4 handled above or
                # below; here unit-level open test uses the first minute/hour.
                if not is_market_open_at(cursor):
                    reason = closure_reason(cursor)
            if reason is not None:
                if current_reason == reason and current_closure_end == cursor:
                    current_closure_end = cursor + closure_step
                    current_closure_units += 1
                else:
                    flush_closure()
                    current_reason = reason
                    current_closure_start = cursor
                    current_closure_end = cursor + closure_step
                    current_closure_units = 1
                summary_counts[reason] = summary_counts.get(reason, 0) + 1
            else:
                flush_closure()
            cursor += closure_step
        flush_closure()

    ratio = (
        round(len(present_expected) / len(expected), 6) if expected else None
    )
    return {
        "contract": "BA60_HISTORY_COVERAGE_V1",
        "provider_id": provider_id,
        "instrument_id": instrument_id,
        "timeframe": timeframe,
        "range": {"start": _iso(start), "end": _iso(end)},
        "actual": {
            "bars": len(actual_by_open),
            "first_open": _iso(ordered[0].open_time) if ordered else None,
            "last_open": _iso(ordered[-1].open_time) if ordered else None,
            "bars_inside_expected_open_slots": len(present_expected),
            "bars_outside_expected_slots": len(outside),
            "outside_expected_sample": [_iso(slot) for slot in outside[:10]],
        },
        "expected_open_slots": len(expected),
        "missing_expected_slots": len(missing_expected),
        "coverage_ratio_of_expected_open_slots": ratio,
        "contiguous_coverage": blocks,
        "unexpected_gaps": gaps,
        "expected_closures": {
            "rules": [
                "XAUUSD opens Sunday 18:00 NY, closes Friday 17:00 NY",
                "daily maintenance closure 17:00-18:00 NY Monday-Thursday",
                "recognized US market holiday closures/early closes",
            ],
            "summary_counts_of_units": summary_counts,
            "intervals": closures if include_closure_intervals else [],
            "intervals_omitted": not include_closure_intervals,
        },
    }
