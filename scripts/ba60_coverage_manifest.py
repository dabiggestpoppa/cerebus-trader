"""BA-60 coverage manifest CLI (Dukascopy cache -> deterministic receipt).

Reads the raw Dukascopy cache (outside Git), decodes every successfully cached
partition recorded in ``manifest.json``, and builds the BA-60 coverage manifest:

* actual contiguous coverage blocks (per provider/timeframe);
* partitions recorded as FAILED / EMPTY / missing raw file (not acquired);
* expected market closures from the canonical Gold calendar;
* unexpected gaps (missing expected market-open slots with no closure reason).

Nothing is fabricated and no raw data is written into the repository.  The
manifest is printed and optionally written to a JSON receipt path.

Usage:
  python scripts/ba60_coverage_manifest.py --cache-dir <dir> \
      [--timeframe M1 --timeframe H1 --timeframe D1] \
      [--output <json path>]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from ba59_dukascopy_fetch import (  # noqa: E402
    TF_LAYOUT,
    decode_bi5,
    partition_start,
)

from app.forge.service.gold_history import (  # noqa: E402
    HistoryBar,
    build_coverage_manifest,
)

PROVIDER_ID = "dukascopy"
SOURCE = "Dukascopy public historical datafeed (BID candles .bi5)"


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _decode(cache_dir: Path, instrument: str, timeframe: str, key: str):
    layout = TF_LAYOUT[timeframe][0]
    if layout == "day":
        day = datetime.strptime(key, "%Y-%m-%d").date()
    elif layout == "month":
        day = datetime.strptime(key, "%Y-%m").date()
    else:
        day = datetime.strptime(key, "%Y").date()
    raw_path = cache_dir / "raw" / instrument / timeframe / f"{key}.bi5"
    body = raw_path.read_bytes()
    start = partition_start(layout, day)
    return decode_bi5(body, start, Decimal("1000"))


def _bars_from_cache(cache_dir: Path, instrument: str, timeframe: str, keys: list[str]):
    bars: list[HistoryBar] = []
    partitions: list[dict[str, object]] = []
    inactive_skipped = 0
    for key in keys:
        raw_path = cache_dir / "raw" / instrument / timeframe / f"{key}.bi5"
        if not raw_path.is_file():
            partitions.append({"partition": key, "status": "MISSING_RAW_FILE"})
            continue
        try:
            decoded = _decode(cache_dir, instrument, timeframe, key)
        except Exception as exc:  # malformed cache entry is reported, never hidden
            partitions.append(
                {"partition": key, "status": "DECODE_FAILED", "detail": type(exc).__name__}
            )
            continue
        accepted = 0
        for bar in decoded:
            if not getattr(bar, "active", True):
                inactive_skipped += 1
                continue
            bars.append(
                HistoryBar(
                    open_time=bar.open_time,
                    open=Decimal(str(bar.open)),
                    high=Decimal(str(bar.high)),
                    low=Decimal(str(bar.low)),
                    close=Decimal(str(bar.close)),
                    volume=Decimal(str(getattr(bar, "volume", 0) or 0)),
                )
            )
            accepted += 1
        partitions.append(
            {
                "partition": key,
                "status": "DECODED",
                "raw_sha256": None,
                "bars": accepted,
            }
        )
    bars.sort(key=lambda b: b.open_time)
    return bars, partitions, inactive_skipped


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", required=True)
    parser.add_argument("--instrument", default="XAUUSD")
    parser.add_argument(
        "--timeframe",
        action="append",
        choices=sorted(TF_LAYOUT),
        help="Timeframe to include (repeatable; default: all cached timeframes)",
    )
    parser.add_argument("--output", default=None, help="Optional JSON receipt path")
    args = parser.parse_args(argv)

    cache_dir = Path(args.cache_dir)
    manifest_path = cache_dir / "manifest.json"
    if not manifest_path.is_file():
        print(f"manifest not found: {manifest_path}", file=sys.stderr)
        return 2
    cache_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = cache_manifest.get("partitions", {})
    instrument = args.instrument
    timeframes = args.timeframe or sorted(TF_LAYOUT)

    report: dict = {
        "contract": "BA60_COVERAGE_MANIFEST_V1",
        "instrument_id": instrument,
        "provider_id": PROVIDER_ID,
        "source": SOURCE,
        "raw_cache_location": "outside Git (operator-local cache)",
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "cache_manifest": {
            "entries": len(entries),
            "status_counts": dict(Counter(str(v.get("status")) for v in entries.values())),
        },
        "timeframes": {},
    }

    for timeframe in timeframes:
        prefix = f"{instrument}:{timeframe}:"
        tf_entries = {
            key.split(":", 2)[2]: value
            for key, value in entries.items()
            if key.startswith(prefix)
        }
        if not tf_entries:
            report["timeframes"][timeframe] = {
                "status": "NO_CACHE_ENTRIES",
                "partitions": {},
            }
            continue
        ok_keys = sorted(
            key
            for key, value in tf_entries.items()
            if value.get("status") == "OK"
            and (cache_dir / "raw" / instrument / timeframe / f"{key}.bi5").is_file()
        )
        not_acquired = {
            key: {
                "status": value.get("status"),
                "http_status": value.get("http_status"),
                "attempts": value.get("attempts"),
                "url": value.get("url"),
            }
            for key, value in sorted(tf_entries.items())
            if key not in ok_keys
        }
        bars, decoded_partitions, inactive_skipped = _bars_from_cache(
            cache_dir, instrument, timeframe, ok_keys
        )
        by_key = {item["partition"]: item for item in decoded_partitions}
        partition_rows = []
        for key in ok_keys:
            info = dict(by_key.get(key, {"partition": key, "status": "MISSING_RAW_FILE"}))
            info["raw_sha256"] = tf_entries[key].get("raw_sha256")
            partition_rows.append(info)
        coverage = build_coverage_manifest(
            bars,
            timeframe=timeframe,
            provider_id=PROVIDER_ID,
            instrument_id=instrument,
        ) if bars else {
            "timeframe": timeframe,
            "provider_id": PROVIDER_ID,
            "instrument_id": instrument,
            "bars": 0,
            "contiguous_blocks": [],
            "unexpected_gaps": [],
            "expected_closures": [],
        }
        report["timeframes"][timeframe] = {
            "status": "AVAILABLE" if bars else "EMPTY",
            "cache_entries": len(tf_entries),
            "ok_partitions_expected": len(ok_keys) + len(
                [k for k, v in tf_entries.items() if v.get("status") == "OK" and k not in ok_keys]
            ),
            "ok_partitions_decoded": len(
                [p for p in partition_rows if p.get("status") == "DECODED"]
            ),
            "not_acquired_partitions": not_acquired,
            "not_acquired_count": len(not_acquired),
            "missing_raw_for_ok_manifest": sorted(
                key
                for key, value in tf_entries.items()
                if value.get("status") == "OK" and key not in ok_keys
            ),
            "partitions": partition_rows,
            "inactive_rows_skipped": inactive_skipped,
            "coverage": coverage,
        }

    text = json.dumps(report, indent=2, sort_keys=True)
    if args.output:
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
