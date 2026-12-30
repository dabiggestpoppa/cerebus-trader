"""BA-60 operator MT5 XAUUSD.PRO M5 CSV validation and import CLI.

Validates the operator-supplied MT5 M5 archive BEFORE any import:

* broker timestamp convention (naive broker-local timestamps + explicit clock);
* 5-minute alignment, OHLC consistency, positive prices, duplicates;
* source symbol identity (``XAUUSD.PRO`` by default);
* raw-file SHA-256 and normalized-dataset SHA-256.

Then imports the validated M5 bars under the provider id ``mt5_xauusd_pro``
and deterministically aggregates complete buckets to H1/H4/D1 using
``gold_history.aggregate_m5``.  M1 is never manufactured from M5; requesting
it is refused.  Raw archives stay outside Git; only normalized observations are
stored, with durable persistence and idempotent ingest.

Usage:
  python scripts/ba60_import_mt5_m5.py --csv <XAUUSD.PRO_M5.csv> \
      --broker-timezone UTC+3 --source-identity operator-2026-archive \
      --aggregate-target H1 --aggregate-target H4 --aggregate-target D1 \
      [--database-url <url>] [--receipt <json path>] [--dry-run]

``--dry-run`` performs validation, aggregation and coverage reporting without a
database connection.  Database URL comes from ``--database-url`` or
``CEREBUS_DATABASE_URL`` and is never printed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.forge.market_data.bars import ProvenanceKind  # noqa: E402
from app.forge.market_data_ingest.canonical import canonicalize  # noqa: E402
from app.forge.market_data_ingest.contract import RawCandle  # noqa: E402
from app.forge.market_data_ingest.registry import build_ingest_registry  # noqa: E402
from app.forge.service.gold_history import (  # noqa: E402
    MT5_PROVIDER_ID,
    MT5_SOURCE_SYMBOL,
    AggregationError,
    HistoryBar,
    MT5ValidationError,
    BrokerClock,
    aggregate_m5,
    build_coverage_manifest,
    parse_broker_clock,
    reconcile_mt5_reports,
    validate_mt5_csv_file,
)
from app.forge.service.model_materialization import XAU_QUALITY_POLICY  # noqa: E402


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _raw_candles(
    bars: tuple[HistoryBar, ...],
    *,
    timeframe: str,
    instrument_id: str,
    source_identity: str,
    source_symbol: str,
    dataset_sha256: str,
    source_file: str,
) -> list[RawCandle]:
    from app.forge.service.gold_history import TIMEFRAME_DELTAS

    step = TIMEFRAME_DELTAS[timeframe]
    candles: list[RawCandle] = []
    for bar in bars:
        open_q = bar.open.quantize(Decimal("0.01"))
        high_q = bar.high.quantize(Decimal("0.01"))
        low_q = bar.low.quantize(Decimal("0.01"))
        close_q = bar.close.quantize(Decimal("0.01"))
        low_q = min(low_q, open_q, close_q)
        high_q = max(high_q, open_q, close_q)
        candles.append(
            RawCandle(
                provider_id=MT5_PROVIDER_ID,
                source_symbol=source_symbol,
                instrument_id=instrument_id,
                timeframe=timeframe,
                open_time=bar.open_time,
                close_time=bar.open_time + step,
                open=open_q,
                high=high_q,
                low=low_q,
                close=close_q,
                volume=bar.volume.quantize(Decimal("0.000001")),
                source_timestamp=bar.open_time,
                provenance=ProvenanceKind.SOURCE_SLICE,
                source_ref=(
                    f"mt5:{source_identity}:{source_file}:{timeframe}:"
                    f"{_iso(bar.open_time)}:{dataset_sha256[:16]}"
                ),
            )
        )
    return candles


def _records_for_series(
    bars: tuple[HistoryBar, ...],
    *,
    timeframe: str,
    instrument_id: str,
    source_identity: str,
    source_symbol: str,
    dataset_sha256: str,
    source_file: str,
    observation_cutoff: datetime,
):
    from app.forge.service.observation_store import record_from_bar

    registry = build_ingest_registry()
    candles = _raw_candles(
        bars,
        timeframe=timeframe,
        instrument_id=instrument_id,
        source_identity=source_identity,
        source_symbol=source_symbol,
        dataset_sha256=dataset_sha256,
        source_file=source_file,
    )
    outcome = canonicalize(
        candles,
        registry,
        XAU_QUALITY_POLICY,
        observation_cutoff=observation_cutoff,
    )
    cutoff_iso = _iso(observation_cutoff)
    records = [
        record_from_bar(
            canonical_bar,
            provenance_class="FIXTURE_REPLAY",
            observed_as_of=cutoff_iso,
            ingested_at=cutoff_iso,
            source_identity=f"{MT5_PROVIDER_ID}:{source_identity}",
        )
        for canonical_bar in outcome.bars
    ]
    return records, outcome.refusal_count


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", required=True, action="append", dest="csv_files", help="MT5 M5 CSV archive (repeat for multi-archive reconciliation)")
    parser.add_argument(
        "--broker-timezone",
        required=True,
        help="Broker server clock for naive MT5 timestamps (IANA zone, UTC+3 or America/New_York+07:00)",
    )
    parser.add_argument(
        "--broker-confirmed",
        action="store_true",
        help="Mark the clock convention as broker-confirmed provenance instead of inferred/declared",
    )
    parser.add_argument("--conflict-ledger", default=None, help="Write the reconciliation conflict ledger JSON outside Git")
    parser.add_argument("--source-identity", required=True)
    parser.add_argument("--source-symbol", default=MT5_SOURCE_SYMBOL)
    parser.add_argument("--instrument", default="XAUUSD")
    parser.add_argument(
        "--aggregate-target",
        action="append",
        choices=["M1", "H1", "H4", "D1"],
        default=None,
        help="Target timeframe(s) to aggregate from M5 (default: H1)",
    )
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--receipt", default=None)
    parser.add_argument("--batch", type=int, default=2000)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    targets = args.aggregate_target or ["H1"]
    receipt: dict = {
        "contract": "BA60_MT5_M5_IMPORT_V1",
        "provider_id": MT5_PROVIDER_ID,
        "source_symbol": args.source_symbol,
        "instrument_id": args.instrument,
        "source_identity": args.source_identity,
        "provenance_class": "FIXTURE_REPLAY",
        "provenance_kind": ProvenanceKind.SOURCE_SLICE.value,
        "raw_data_location": "outside Git (operator-supplied CSV)",
        "aggregation_targets": targets,
        "M1_FROM_M5_FORBIDDEN": True,
    }
    try:
        clock = parse_broker_clock(
            args.broker_timezone,
            provenance="BROKER_CONFIRMED" if args.broker_confirmed else None,
        )
        reports = []
        csv_paths = list(args.csv_files or [])
        for csv_path in csv_paths:
            per_identity = args.source_identity
            if len(csv_paths) > 1:
                per_identity = f"{args.source_identity}:{Path(csv_path).name}"
            reports.append(
                validate_mt5_csv_file(
                    csv_path,
                    broker_clock=clock,
                    source_identity=per_identity,
                    source_symbol=args.source_symbol,
                    instrument_id=args.instrument,
                )
            )
        reconciliation = reconcile_mt5_reports(reports)
    except MT5ValidationError as exc:
        receipt["status"] = "REFUSED"
        receipt["code"] = exc.code
        receipt["detail"] = exc.detail
        receipt["errors"] = list(exc.errors[:50])
        text = json.dumps(receipt, indent=2, sort_keys=True)
        if args.receipt:
            Path(args.receipt).parent.mkdir(parents=True, exist_ok=True)
            Path(args.receipt).write_text(text + "\n", encoding="utf-8")
        print(text, file=sys.stderr)
        return 2

    report = reports[0]
    canonical_bars = reconciliation.bars
    canonical_digest = reconciliation.canonical_dataset_sha256
    canonical_source_file = "+".join(item.source_file for item in reports)
    canonical_identity = args.source_identity if len(reports) == 1 else f"{args.source_identity}:reconciled"
    receipt["source_identity"] = canonical_identity
    receipt["sources"] = [item.receipt() for item in reports]
    receipt["validation"] = report.receipt() if len(reports) == 1 else {
        "archives": [item.receipt() for item in reports],
        "reconciliation": reconciliation.summary,
    }
    receipt["reconciliation"] = reconciliation.summary
    receipt["conflict_ledger_entries"] = len(reconciliation.conflict_ledger)
    if args.conflict_ledger:
        ledger_path = Path(args.conflict_ledger)
        ledger_path.parent.mkdir(parents=True, exist_ok=True)
        ledger_path.write_text(
            json.dumps(list(reconciliation.conflict_ledger), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    receipt["broker_clock_provenance"] = clock.alignment_provenance
    receipt["broker_clock_confirmed"] = clock.broker_confirmed
    receipt["coverage_m5"] = build_coverage_manifest(
        canonical_bars,
        timeframe="M5",
        provider_id=MT5_PROVIDER_ID,
        instrument_id=args.instrument,
    )
    receipt["aggregations"] = {}
    aggregated: dict[str, tuple[HistoryBar, ...]] = {}
    for target in targets:
        try:
            result = aggregate_m5(canonical_bars, target)
        except AggregationError as exc:
            receipt["status"] = "REFUSED"
            receipt["code"] = exc.code
            receipt["detail"] = exc.detail
            text = json.dumps(receipt, indent=2, sort_keys=True)
            if args.receipt:
                Path(args.receipt).parent.mkdir(parents=True, exist_ok=True)
                Path(args.receipt).write_text(text + "\n", encoding="utf-8")
            print(text, file=sys.stderr)
            return 2
        aggregated[target] = result.bars
        receipt["aggregations"][target] = {
            **result.payload(),
            "coverage": build_coverage_manifest(
                result.bars,
                timeframe=target,
                provider_id=MT5_PROVIDER_ID,
                instrument_id=args.instrument,
            ),
        }

    if args.dry_run:
        receipt["status"] = "VALIDATED_DRY_RUN"
        receipt["store"] = {}
        text = json.dumps(receipt, indent=2, sort_keys=True)
        if args.receipt:
            Path(args.receipt).parent.mkdir(parents=True, exist_ok=True)
            Path(args.receipt).write_text(text + "\n", encoding="utf-8")
        print(text)
        return 0

    url = (
        args.database_url
        or (os.environ.get("CEREBUS_DATABASE_URL") or "").strip()
        or (os.environ.get("FORGE_DATABASE_URL") or "").strip()
    )
    if not url:
        print("CEREBUS_DATABASE_URL is required (or use --dry-run)", file=sys.stderr)
        return 2
    from app.forge.service.database import DatabaseRuntime
    from app.forge.service.observation_store import SqlObservationStore

    runtime = DatabaseRuntime(url=url)
    if not runtime.connect():
        print(
            f"database unavailable: {runtime.status} ({runtime.last_error})",
            file=sys.stderr,
        )
        return 3
    observation_cutoff = datetime.now(timezone.utc)
    cutoff_iso = _iso(observation_cutoff)
    receipt["observation_cutoff"] = cutoff_iso
    receipt["store"] = {}
    try:
        store = SqlObservationStore(runtime.connection, lock=runtime.lock)
        series: list[tuple[str, tuple[HistoryBar, ...]]] = [("M5", canonical_bars)]
        series.extend((target, aggregated[target]) for target in targets)
        for timeframe, bars in series:
            records, refused = _records_for_series(
                bars,
                timeframe=timeframe,
                instrument_id=args.instrument,
                source_identity=canonical_identity,
                source_symbol=args.source_symbol,
                dataset_sha256=canonical_digest,
                source_file=canonical_source_file,
                observation_cutoff=observation_cutoff,
            )
            outcome = store.ingest_many(records, as_of=cutoff_iso, chunk_size=args.batch)
            receipt["store"][timeframe] = {
                "records": len(records),
                "canonical_refused": refused,
                **outcome,
            }
        receipt["status"] = "IMPORTED"
    finally:
        runtime.close()

    text = json.dumps(receipt, indent=2, sort_keys=True)
    if args.receipt:
        Path(args.receipt).parent.mkdir(parents=True, exist_ok=True)
        Path(args.receipt).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
