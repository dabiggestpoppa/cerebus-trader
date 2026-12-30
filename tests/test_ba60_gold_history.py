"""BA-60 Phase 1 historical data integrity tests (no raw data needed)."""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from app.forge.service.gold_calendar import NY, expected_h1_slots, is_market_open_at
from app.forge.service.gold_history import (
    MT5_PROVIDER_ID,
    MT5_SOURCE_SYMBOL,
    AggregationError,
    HistoryBar,
    MT5ValidationError,
    aggregate_m5,
    build_coverage_manifest,
    parse_broker_clock,
    parse_mt5_csv_text,
    validate_mt5_csv_file,
)

ROOT = Path(__file__).resolve().parents[1]
UTC = timezone.utc
BROKER_OFFSET = timedelta(hours=3)


def ny(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=NY).astimezone(UTC)


def m5_slots(start: datetime, end: datetime) -> list[datetime]:
    slots: list[datetime] = []
    cursor = start
    while cursor < end:
        if is_market_open_at(cursor):
            slots.append(cursor)
        cursor += timedelta(minutes=5)
    return slots


def make_rows(slots: list[datetime]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for index, slot in enumerate(slots):
        broker = slot + BROKER_OFFSET
        base = Decimal("4300.00") + Decimal(index % 12) * Decimal("0.10")
        open_ = base
        close = base + Decimal("0.05")
        high = close + Decimal("0.10")
        low = open_ - Decimal("0.10")
        rows.append(
            {
                "Date": broker.strftime("%Y.%m.%d"),
                "Time": broker.strftime("%H:%M:%S"),
                "Open": format(open_, "f"),
                "High": format(high, "f"),
                "Low": format(low, "f"),
                "Close": format(close, "f"),
                "TickVol": str(10 + (index % 3)),
                "Vol": "0",
                "Spread": "0",
                "Symbol": MT5_SOURCE_SYMBOL,
            }
        )
    return rows


def csv_text(rows: list[dict[str, str]]) -> str:
    columns = ["Date", "Time", "Open", "High", "Low", "Close", "TickVol", "Vol", "Spread", "Symbol"]
    lines = [",".join(columns)]
    for row in rows:
        lines.append(",".join(row[column] for column in columns))
    return "\n".join(lines) + "\n"


@pytest.fixture(scope="module")
def full_slots() -> list[datetime]:
    # Sunday 18:00 NY open through Monday 19:00 NY, spanning the 17:00-18:00
    # daily closure so broker clock convention validation is deterministic.
    return m5_slots(ny(2026, 1, 4, 18), ny(2026, 1, 5, 19))


@pytest.fixture(scope="module")
def full_rows(full_slots) -> list[dict[str, str]]:
    return make_rows(full_slots)


def parse_rows(rows, **kwargs):
    kwargs.setdefault("source_identity", "operator-2026-archive")
    return parse_mt5_csv_text(
        csv_text(rows),
        broker_clock=parse_broker_clock("UTC+3"),
        **kwargs,
    )


def test_ba60_h1_broker_clock_parsing_and_normalization():
    assert parse_broker_clock("UTC+3").identifier == "UTC+03:00"
    assert parse_broker_clock("GMT-04:30").identifier == "UTC-04:30"
    assert parse_broker_clock("America/New_York").identifier == "America/New_York"
    with pytest.raises(MT5ValidationError) as exc:
        parse_broker_clock("")
    assert exc.value.code == "BROKER_CLOCK_REQUIRED"
    with pytest.raises(MT5ValidationError) as exc:
        parse_broker_clock("Mars/Olympus")
    assert exc.value.code == "BROKER_CLOCK_INVALID"


def test_ba60_h2_valid_mt5_archive_validation_and_identity(full_slots, full_rows):
    report = parse_rows(full_rows)
    assert report.provider_id == MT5_PROVIDER_ID == "mt5_xauusd_pro"
    assert report.source_symbol == "XAUUSD.PRO"
    assert report.timeframe == "M5"
    assert report.source_identity == "operator-2026-archive"
    assert report.broker_clock == "UTC+03:00"
    assert report.broker_clock_verified is True
    assert report.total_rows == len(full_slots)
    assert report.accepted_rows == len(full_slots)
    assert report.duplicate_rows_deduplicated == 0
    assert report.first_utc == "2026-01-04T23:00:00Z"
    assert report.last_utc == "2026-01-05T23:55:00Z"
    assert report.validation["timestamp_naive_local"] is True
    assert report.validation["timestamp_convention_verified"] is True
    assert report.validation["closed_slots_inside_span"] == 12  # 17:00-18:00 NY
    assert report.validation["ohlc_consistent"] is True
    assert report.validation["precision"] == "0.01 canonical XAUUSD"
    assert report.validation["source_symbol_checked"] is True
    assert report.validation["duplicates"] == {"identical_deduplicated": 0, "conflicting": 0}
    assert len(report.normalized_dataset_sha256) == 64
    receipt = report.receipt()
    assert receipt["contract"] == "BA60_MT5_M5_VALIDATION_V1"
    assert receipt["dataset_hashes"]["normalized_dataset_sha256"] == report.normalized_dataset_sha256
    assert receipt["broker_clock"] == "UTC+03:00"


def test_ba60_h3_validation_refusals(full_rows):
    # Source identity.
    with pytest.raises(MT5ValidationError) as exc:
        parse_rows(full_rows, source_identity="  ")
    assert exc.value.code == "SOURCE_IDENTITY_REQUIRED"

    # Missing columns / empty.
    with pytest.raises(MT5ValidationError) as exc:
        parse_mt5_csv_text(
            "Date,Time,Open,Low,Close\n2026.01.05,02:00:00,1,1,1\n",
            broker_clock=parse_broker_clock("UTC+3"),
            source_identity="op",
        )
    assert exc.value.code in {"CSV_COLUMNS_MISSING", "MT5_VALIDATION_FAILED"}
    with pytest.raises(MT5ValidationError) as exc:
        parse_mt5_csv_text(
            "Date,Time,Open,High,Low,Close\n",
            broker_clock=parse_broker_clock("UTC+3"),
            source_identity="op",
        )
    assert exc.value.code == "CSV_EMPTY"

    # OHLC inconsistency.
    bad_ohlc = copy.deepcopy(full_rows)
    bad_ohlc[5]["High"] = "4299.90"
    with pytest.raises(MT5ValidationError) as exc:
        parse_rows(bad_ohlc)
    assert exc.value.code == "MT5_VALIDATION_FAILED"
    assert any("OHLC inconsistent" in e for e in exc.value.errors)

    # Precision exceeds canonical 0.01.
    bad_precision = copy.deepcopy(full_rows)
    bad_precision[5]["Open"] = "4300.123"
    with pytest.raises(MT5ValidationError) as exc:
        parse_rows(bad_precision)
    assert exc.value.code == "MT5_VALIDATION_FAILED"
    assert any("precision" in e for e in exc.value.errors)

    # Misaligned timestamp.
    bad_time = copy.deepcopy(full_rows)
    bad_time[5]["Time"] = "02:03:00"
    with pytest.raises(MT5ValidationError) as exc:
        parse_rows(bad_time)
    assert exc.value.code == "MT5_VALIDATION_FAILED"

    # Symbol identity must match XAUUSD.PRO.
    bad_symbol = copy.deepcopy(full_rows)
    bad_symbol[5]["Symbol"] = "XAUUSD"
    with pytest.raises(MT5ValidationError) as exc:
        parse_rows(bad_symbol)
    assert exc.value.code == "MT5_VALIDATION_FAILED"
    assert any("symbol" in e for e in exc.value.errors)

    # Conflicting duplicate timestamp is refused, not silently overwritten.
    conflict = copy.deepcopy(full_rows)
    changed = copy.deepcopy(full_rows[5])
    changed["Close"] = "4300.50"
    changed["High"] = "4301.00"
    conflict.append(changed)
    with pytest.raises(MT5ValidationError) as exc:
        parse_rows(conflict)
    assert exc.value.code == "MT5_VALIDATION_FAILED"
    assert any("conflicting duplicate timestamp" in e for e in exc.value.errors)


def test_ba60_h4_identical_duplicates_deduplicated_and_hashes_deterministic(
    tmp_path, full_rows
):
    rows = copy.deepcopy(full_rows)
    rows.append(copy.deepcopy(full_rows[5]))
    report = parse_rows(rows)
    assert report.total_rows == len(full_rows) + 1
    assert report.accepted_rows == len(full_rows)
    assert report.duplicate_rows_deduplicated == 1
    assert report.validation["duplicates"] == {"identical_deduplicated": 1, "conflicting": 0}

    first_path = tmp_path / "XAUUSD.PRO_M5.csv"
    data = csv_text(full_rows).encode("utf-8")
    first_path.write_bytes(data)
    first = validate_mt5_csv_file(
        first_path,
        broker_clock="UTC+3",
        source_identity="operator-2026-archive",
    )
    assert first.source_file == "XAUUSD.PRO_M5.csv"
    assert first.file_sha256 == hashlib.sha256(data).hexdigest()
    assert first.normalized_dataset_sha256 == parse_rows(full_rows).normalized_dataset_sha256

    mutated_rows = copy.deepcopy(full_rows)
    mutated_rows[10]["Open"] = "4300.91"
    mutated_rows[10]["High"] = "4301.10"
    mutated_path = tmp_path / "XAUUSD.PRO_M5_mutated.csv"
    mutated_path.write_bytes(csv_text(mutated_rows).encode("utf-8"))
    mutated = validate_mt5_csv_file(
        mutated_path,
        broker_clock="UTC+3",
        source_identity="operator-2026-archive",
    )
    assert mutated.file_sha256 != first.file_sha256
    assert mutated.normalized_dataset_sha256 != first.normalized_dataset_sha256


def test_ba60_h5_broker_clock_convention_underdetermined_and_mismatch(full_rows):
    # Only one open hour with no canonical closure -> underdetermined.
    short = make_rows(m5_slots(ny(2026, 1, 5, 10), ny(2026, 1, 5, 11)))
    with pytest.raises(MT5ValidationError) as exc:
        parse_rows(short)
    assert exc.value.code == "BROKER_CLOCK_UNDERDETERMINED"

    # Declaring UTC while timestamps are actually broker UTC+3 shifts bars
    # into the canonical 17:00-18:00 NY closure.
    with pytest.raises(MT5ValidationError) as exc:
        parse_mt5_csv_text(
            csv_text(full_rows),
            broker_clock=parse_broker_clock("UTC"),
            source_identity="operator-2026-archive",
        )
    assert exc.value.code == "BROKER_CLOCK_CONVENTION_MISMATCH"


def test_ba60_h6_m5_to_h1_deterministic_aggregation_and_incomplete_buckets(full_slots):
    report = parse_rows(make_rows(full_slots))
    h1 = aggregate_m5(report.bars, "H1")
    # 23 open hourly buckets before the daily break + 1 after it = 24.
    assert h1.target_timeframe == "H1"
    assert len(h1.bars) == 24
    assert h1.complete_buckets == 24
    assert h1.incomplete_buckets == ()
    assert h1.bars[0].open_time == datetime(2026, 1, 4, 23, 0, tzinfo=UTC)
    assert h1.bars[0].open == report.bars[0].open
    assert h1.bars[0].high == max(b.high for b in report.bars[:12])
    assert h1.bars[0].low == min(b.low for b in report.bars[:12])
    assert h1.bars[0].close == report.bars[11].close
    assert h1.bars[0].volume == sum((b.volume for b in report.bars[:12]), Decimal("0"))
    assert all(bar.open_time.hour != 22 for bar in h1.bars)  # closure bucket
    assert [bar.open_time for bar in h1.bars[-2:]] == [
        datetime(2026, 1, 5, 21, 0, tzinfo=UTC),
        datetime(2026, 1, 5, 23, 0, tzinfo=UTC),
    ]
    assert h1.payload()["bars"] == 24

    # Drop one M5 slot inside the 00:00-01:00 UTC bucket -> that bucket is
    # reported incomplete and omitted; all others remain complete.
    removed = report.bars[12]
    assert removed.open_time == datetime(2026, 1, 5, 0, 0, tzinfo=UTC)
    partial = aggregate_m5([b for b in report.bars if b != removed], "H1")
    assert len(partial.bars) == 23
    assert len(partial.incomplete_buckets) == 1
    gap = partial.incomplete_buckets[0]
    assert gap["bucket_start"] == "2026-01-05T00:00:00Z"
    assert gap["missing_slots"] == 1
    assert gap["first_missing"] == "2026-01-05T00:00:00Z"
    assert partial.bars[0].open_time == h1.bars[0].open_time


def test_ba60_h7_h4_d1_aggregation_and_m1_forbidden(full_slots, full_rows):
    report = parse_rows(full_rows)
    h4 = aggregate_m5(report.bars, "H4")
    assert h4.target_timeframe == "H4"
    assert len(h4.bars) >= 6
    assert all(bar.open_time.hour % 4 == 0 and bar.open_time.minute == 0 for bar in h4.bars)
    # Post-closure 20:00-24:00 UTC H4 bucket has expected open subslots
    # 23:00-24:00 only and must be complete.
    assert h4.bars[-1].open_time == datetime(2026, 1, 5, 20, 0, tzinfo=UTC)
    assert h4.bars[-1].close == report.bars[-1].close

    d1 = aggregate_m5(report.bars, "D1")
    assert [bar.open_time for bar in d1.bars] == [
        datetime(2026, 1, 4, 0, 0, tzinfo=UTC),
        datetime(2026, 1, 5, 0, 0, tzinfo=UTC),
    ]
    assert d1.complete_buckets == 2
    assert d1.incomplete_buckets == ()

    with pytest.raises(AggregationError) as exc:
        aggregate_m5(report.bars, "M1")
    assert exc.value.code == "M1_FROM_M5_FORBIDDEN"
    with pytest.raises(AggregationError) as exc:
        aggregate_m5(report.bars, "M5")
    assert exc.value.code == "UNSUPPORTED_AGGREGATION_TARGET"
    with pytest.raises(AggregationError) as exc:
        aggregate_m5([], "H1")
    assert exc.value.code == "NO_SOURCE_BARS"
    with pytest.raises(AggregationError) as exc:
        aggregate_m5([report.bars[0], report.bars[0]], "H1")
    assert exc.value.code == "DUPLICATE_SOURCE_TIMESTAMP"


def test_ba60_h8_coverage_manifest_contiguous_missing_and_closures(full_rows):
    report = parse_rows(full_rows)
    h1_bars = aggregate_m5(report.bars, "H1")
    start = h1_bars.bars[0].open_time
    end = h1_bars.bars[-1].open_time + timedelta(hours=1)
    manifest = build_coverage_manifest(
        h1_bars.bars,
        timeframe="H1",
        provider_id=MT5_PROVIDER_ID,
        start=start,
        end=end,
    )
    assert manifest["contract"] == "BA60_HISTORY_COVERAGE_V1"
    assert manifest["provider_id"] == "mt5_xauusd_pro"
    assert manifest["expected_open_slots"] == 24
    assert manifest["missing_expected_slots"] == 0
    assert manifest["coverage_ratio_of_expected_open_slots"] == 1.0
    assert manifest["unexpected_gaps"] == []
    assert manifest["actual"]["bars"] == 24
    assert len(manifest["contiguous_coverage"]) == 2  # split at the daily closure
    assert manifest["expected_closures"]["summary_counts_of_units"].get("daily_break", 0) > 0
    assert any(
        interval["reason"] == "daily_break"
        for interval in manifest["expected_closures"]["intervals"]
    )
    assert manifest["expected_closures"]["rules"]

    # Missing 10:00 UTC H1 observation becomes an unexpected gap, while the
    # 17:00-18:00 NY closure remains an expected closure and not a gap.
    dropped = [bar for bar in h1_bars.bars if bar.open_time != datetime(2026, 1, 5, 10, 0, tzinfo=UTC)]
    gap_manifest = build_coverage_manifest(
        dropped,
        timeframe="H1",
        provider_id=MT5_PROVIDER_ID,
        start=start,
        end=end,
    )
    assert gap_manifest["expected_open_slots"] == 24
    assert gap_manifest["missing_expected_slots"] == 1
    assert len(gap_manifest["unexpected_gaps"]) == 1
    assert gap_manifest["unexpected_gaps"][0] == {
        "start": "2026-01-05T10:00:00Z",
        "end": "2026-01-05T11:00:00Z",
        "missing_slots": 1,
    }
    assert gap_manifest["coverage_ratio_of_expected_open_slots"] == round(23 / 24, 6)

    # An observation inside the expected closure is explicitly reported.
    closure_bar = HistoryBar(
        open_time=datetime(2026, 1, 5, 22, 0, tzinfo=UTC),
        open=Decimal("4300.00"),
        high=Decimal("4301.00"),
        low=Decimal("4299.00"),
        close=Decimal("4300.50"),
        volume=Decimal("1"),
    )
    outside = build_coverage_manifest(
        list(h1_bars.bars) + [closure_bar],
        timeframe="H1",
        provider_id=MT5_PROVIDER_ID,
        start=start,
        end=end,
    )
    assert outside["actual"]["bars"] == 25
    assert outside["actual"]["bars_outside_expected_slots"] == 1
    assert outside["actual"]["outside_expected_sample"] == ["2026-01-05T22:00:00Z"]
    assert outside["actual"]["bars_inside_expected_open_slots"] == 24


def test_ba60_h9_import_cli_dry_run_and_m1_refusal(tmp_path, full_rows):
    archive = tmp_path / "XAUUSD.PRO_M5_202601.csv"
    archive.write_text(csv_text(full_rows), encoding="utf-8")
    receipt_path = tmp_path / "receipt.json"
    script = ROOT / "scripts/ba60_import_mt5_m5.py"
    completed = subprocess.run(
        [
            sys.executable,
            str(script),
            "--csv",
            str(archive),
            "--broker-timezone",
            "UTC+3",
            "--source-identity",
            "operator-2026-archive",
            "--aggregate-target",
            "H1",
            "--dry-run",
            "--receipt",
            str(receipt_path),
        ],
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert completed.returncode == 0, completed.stderr
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt["status"] == "VALIDATED_DRY_RUN"
    assert receipt["provider_id"] == "mt5_xauusd_pro"
    assert receipt["source_symbol"] == "XAUUSD.PRO"
    assert receipt["M1_FROM_M5_FORBIDDEN"] is True
    assert receipt["raw_data_location"].startswith("outside Git")
    assert receipt["validation"]["rows"]["accepted_unique"] == len(full_rows)
    assert receipt["validation"]["dataset_hashes"]["raw_file_sha256"]
    assert receipt["coverage_m5"]["contract"] == "BA60_HISTORY_COVERAGE_V1"
    assert receipt["aggregations"]["H1"]["bars"] == 24

    refused = subprocess.run(
        [
            sys.executable,
            str(script),
            "--csv",
            str(archive),
            "--broker-timezone",
            "UTC+3",
            "--source-identity",
            "operator-2026-archive",
            "--aggregate-target",
            "M1",
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert refused.returncode == 2
    refused_receipt = json.loads(refused.stderr)
    assert refused_receipt["status"] == "REFUSED"
    assert refused_receipt["code"] == "M1_FROM_M5_FORBIDDEN"

    # Invalid archive is refused before any aggregation/import.
    bad = tmp_path / "bad.csv"
    bad.write_text("Date,Time,Open,High,Low,Close\n2026.01.05,02:00:00,4300,4299,4298,4300\n", encoding="utf-8")
    invalid = subprocess.run(
        [
            sys.executable,
            str(script),
            "--csv",
            str(bad),
            "--broker-timezone",
            "UTC+3",
            "--source-identity",
            "operator-2026-archive",
            "--dry-run",
        ],
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert invalid.returncode == 2
    invalid_receipt = json.loads(invalid.stderr)
    assert invalid_receipt["status"] == "REFUSED"
    assert invalid_receipt["code"] in {"CSV_EMPTY", "MT5_VALIDATION_FAILED"}
