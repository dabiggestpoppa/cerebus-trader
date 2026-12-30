"""BA-59 historical XAUUSD import CLI (Dukascopy cache -> CEREBUS persistence).

Reads the raw ``.bi5`` partitions downloaded by ``ba59_dukascopy_fetch.py``
(outside Git), decodes them with the official record layout, quantizes prices
to the canonical XAUUSD precision (0.01), and imports the observations through
the existing CEREBUS ingestion and persistence contracts:

    cached bi5 partition
      -> RawCandle (provider dukascopy, provenance SOURCE_SLICE)
      -> market_data_ingest.canonical.canonicalize (III.1 rules, REAL kernel)
      -> record_from_bar (observation store contract)
      -> SqlObservationStore.ingest_many (durable, idempotent, revision-safe)

Nothing is fabricated: bars that fail OHLC integrity are refused by the kernel
and counted.  Inactive filler rows (zero volume, flat OHLC) are excluded before
canonicalization and reported separately.

Usage:
  python scripts/ba59_import_history.py --cache-dir <dir> \\
      --timeframe M1 --timeframe H1 --timeframe D1 \\
      [--start YYYY-MM-DD] [--end YYYY-MM-DD] [--receipt <json path>]

Database URL comes from ``--database-url`` or ``CEREBUS_DATABASE_URL`` and is
never printed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from ba59_dukascopy_fetch import (  # noqa: E402
    RECORD_SIZE,
    TF_LAYOUT,
    Fetcher,
    decode_bi5,
    partition_key,
    partition_start,
    partitions,
)

from app.forge.market_data.bars import ProvenanceKind, TIMEFRAME_MINUTES  # noqa: E402
from app.forge.market_data_ingest.canonical import canonicalize  # noqa: E402
from app.forge.market_data_ingest.contract import RawCandle  # noqa: E402
from app.forge.market_data_ingest.registry import build_ingest_registry  # noqa: E402
from app.forge.service.database import DatabaseRuntime  # noqa: E402
from app.forge.service.model_materialization import XAU_QUALITY_POLICY  # noqa: E402
from app.forge.service.observation_store import (  # noqa: E402
    SqlObservationStore,
    record_from_bar,
)

PROVIDER_ID = "dukascopy"
SOURCE_SYMBOL = "XAU/USD"
QUANTUM = Decimal("0.01")


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _quantize_bar(bar) -> tuple[Decimal, Decimal, Decimal, Decimal, int]:
    """Quantize to canonical XAUUSD 0.01 precision, preserving OHLC bounds."""

    open_q = bar.open.quantize(QUANTUM, rounding=ROUND_HALF_UP)
    close_q = bar.close.quantize(QUANTUM, rounding=ROUND_HALF_UP)
    high_q = bar.high.quantize(QUANTUM, rounding=ROUND_HALF_UP)
    low_q = bar.low.quantize(QUANTUM, rounding=ROUND_HALF_UP)
    adjustments = 0
    bound_low = min(open_q, close_q)
    bound_high = max(open_q, close_q)
    if low_q > bound_low:
        low_q = bound_low
        adjustments += 1
    if high_q < bound_high:
        high_q = bound_high
        adjustments += 1
    return open_q, high_q, low_q, close_q, adjustments


def _decode_partition(cache_dir: Path, instrument: str, timeframe: str, key: str):
    layout = TF_LAYOUT[timeframe][0]
    day = datetime.strptime(key, "%Y-%m-%d" if layout == "day" else "%Y-%m" if layout == "month" else "%Y").date()
    raw_path = cache_dir / "raw" / instrument / timeframe / f"{key}.bi5"
    body = raw_path.read_bytes()
    scale = Decimal("1000")
    start = partition_start(layout, day)
    return decode_bi5(body, start, scale)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", required=True)
    parser.add_argument("--instrument", default="XAUUSD")
    parser.add_argument(
        "--timeframe",
        action="append",
        choices=sorted(TF_LAYOUT),
        required=True,
        help="Timeframe to import (repeatable)",
    )
    parser.add_argument("--start", help="UTC date YYYY-MM-DD lower bound (inclusive)")
    parser.add_argument("--end", help="UTC date YYYY-MM-DD upper bound (inclusive)")
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--receipt", default=None)
    parser.add_argument("--batch", type=int, default=2000)
    args = parser.parse_args(argv)

    url = (
        args.database_url
        or (os.environ.get("CEREBUS_DATABASE_URL") or "").strip()
        or (os.environ.get("FORGE_DATABASE_URL") or "").strip()
    )
    if not url:
        print("CEREBUS_DATABASE_URL is required", file=sys.stderr)
        return 2

    cache_dir = Path(args.cache_dir)
    start_bound = date.fromisoformat(args.start) if args.start else None
    end_bound = date.fromisoformat(args.end) if args.end else None
    instrument = args.instrument

    runtime = DatabaseRuntime(url=url)
    if not runtime.connect():
        print(
            f"database unavailable: {runtime.status} ({runtime.last_error})",
            file=sys.stderr,
        )
        return 3
    store = SqlObservationStore(runtime.connection, lock=runtime.lock)
    registry = build_ingest_registry()
    observation_cutoff = datetime.now(timezone.utc)
    cutoff_iso = _iso(observation_cutoff)
    fetcher = Fetcher(cache_dir)  # only to read its manifest; no network call
    manifest = fetcher.manifest.get("partitions", {})

    receipt: dict = {
        "contract": "BA59_HISTORICAL_IMPORT_V1",
        "instrument": instrument,
        "provider_id": PROVIDER_ID,
        "source": "Dukascopy public historical datafeed (BID candles .bi5)",
        "provenance_class": "FIXTURE_REPLAY",
        "provenance_kind": ProvenanceKind.SOURCE_SLICE.value,
        "quantization": {
            "source_scale": "0.001 USD (bi5 integer / 1000)",
            "canonical_precision": "0.01 USD",
            "rule": "ROUND_HALF_UP to 0.01; high/low widened only when needed to contain rounded open/close",
        },
        "observation_cutoff": cutoff_iso,
        "timeframes": {},
    }

    try:
        for timeframe in args.timeframe:
            step = timedelta(minutes=TIMEFRAME_MINUTES[timeframe])
            rows = 0
            refused_total = 0
            adjustments_total = 0
            inactive_skipped = 0
            digest_hash = hashlib.sha256()
            first_open: str | None = None
            last_open: str | None = None
            totals = {"applied": 0, "deduplicated": 0, "revised": 0, "total": 0}
            partition_keys = sorted(
                key
                for key in (
                    k.split(":", 2)[2]
                    for k in manifest
                    if k.startswith(f"{instrument}:{timeframe}:")
                    and manifest[k].get("status") == "OK"
                )
            )
            if not partition_keys:
                receipt["timeframes"][timeframe] = {
                    "status": "NO_CACHED_PARTITIONS",
                    "rows": 0,
                }
                print(f"{timeframe}: no cached partitions", file=sys.stderr)
                continue
            for key in partition_keys:
                raw_path = cache_dir / "raw" / instrument / timeframe / f"{key}.bi5"
                if not raw_path.exists():
                    continue
                decoded = _decode_partition(cache_dir, instrument, timeframe, key)
                candles: list[RawCandle] = []
                for bar in decoded:
                    day = bar.open_time.date()
                    if start_bound and day < start_bound:
                        continue
                    if end_bound and day > end_bound:
                        continue
                    if not bar.active:
                        inactive_skipped += 1
                        continue
                    open_q, high_q, low_q, close_q, adjustments = _quantize_bar(bar)
                    adjustments_total += adjustments
                    open_time = bar.open_time
                    close_time = open_time + step
                    candles.append(
                        RawCandle(
                            provider_id=PROVIDER_ID,
                            source_symbol=SOURCE_SYMBOL,
                            instrument_id=instrument,
                            timeframe=timeframe,
                            open_time=open_time,
                            close_time=close_time,
                            open=open_q,
                            high=high_q,
                            low=low_q,
                            close=close_q,
                            volume=bar.volume.quantize(Decimal("0.000001")),
                            source_timestamp=open_time,
                            provenance=ProvenanceKind.SOURCE_SLICE,
                            source_ref=(
                                f"dukascopy:{instrument}:{timeframe}:{key}:"
                                f"{_iso(open_time)}"
                            ),
                        )
                    )
                if not candles:
                    continue
                outcome = canonicalize(
                    candles,
                    registry,
                    XAU_QUALITY_POLICY,
                    observation_cutoff=observation_cutoff,
                )
                refused_total += outcome.refusal_count
                records = []
                for canonical_bar in outcome.bars:
                    records.append(
                        record_from_bar(
                            canonical_bar,
                            provenance_class="FIXTURE_REPLAY",
                            observed_as_of=cutoff_iso,
                            ingested_at=cutoff_iso,
                            source_identity=PROVIDER_ID,
                        )
                    )
                    row = {
                        "open_time": canonical_bar.open_time.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                        "open": format(canonical_bar.open, "f"),
                        "high": format(canonical_bar.high, "f"),
                        "low": format(canonical_bar.low, "f"),
                        "close": format(canonical_bar.close, "f"),
                        "volume": format(canonical_bar.volume, "f") if canonical_bar.volume is not None else None,
                    }
                    digest_hash.update(
                        (json.dumps(row, sort_keys=True) + "\n").encode("utf-8")
                    )
                    rows += 1
                    if first_open is None:
                        first_open = row["open_time"]
                    last_open = row["open_time"]
                result = store.ingest_many(records, as_of=cutoff_iso, chunk_size=args.batch)
                for name in totals:
                    totals[name] += result[name]
            entry = {
                "status": "IMPORTED" if rows else "NO_ROWS",
                "partitions": len(partition_keys),
                "rows": rows,
                "refused": refused_total,
                "inactive_skipped": inactive_skipped,
                "price_bound_adjustments": adjustments_total,
                "first_open": first_open,
                "last_open": last_open,
                "dataset_sha256": digest_hash.hexdigest(),
                "store": totals,
            }
            receipt["timeframes"][timeframe] = entry
            print(
                f"{timeframe}: rows={rows} refused={refused_total} "
                f"inactive_skipped={inactive_skipped} "
                f"store={totals} coverage={first_open}..{last_open}",
                file=sys.stderr,
            )
    finally:
        runtime.close()

    text = json.dumps(receipt, indent=2, sort_keys=True)
    if args.receipt:
        path = Path(args.receipt)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
