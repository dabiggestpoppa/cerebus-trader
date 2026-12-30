"""Publish governed historical XAU model snapshots from verified M5 observations.

Reads normalized M5 observations for ONE provider from the durable observation
store, materializes the frozen ``XAU.GAME.L1_L2_L3.V1`` model at one cutoff per
weekday (08:05 America/New_York, after the 00:00-08:00 NY seed window closes),
and publishes each snapshot into the durable governed snapshot store.  This
replaces historical ``HISTORICAL_UNAVAILABLE`` responses with governed
snapshots wherever sufficient verified observations exist.

The raw operator archives stay outside Git; only normalized observations are
read from the database.  No paid service, live feed or model rule is added.

Usage:
    python scripts/ba601_publish_historical_snapshots.py \
        --database-url <url> --provider-id mt5_xauusd_pro \
        [--max-history 512] [--receipt <json path>] [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.forge.market_data.bars import Bar, Finality, ProvenanceKind  # noqa: E402
from app.forge.market_data.quality import QualityFlag  # noqa: E402
from app.forge.service.model_materialization import (  # noqa: E402
    MaterializationUnavailable,
    XauGameMaterializer,
)
from app.forge.service.observation_store import SqlObservationStore  # noqa: E402
from app.forge.service.snapshot_persistence import SqlGovernedSnapshotStore  # noqa: E402

NY = ZoneInfo("America/New_York")


def _parse(value: str) -> datetime:
    moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _build_bars(observations: tuple, provider_id: str) -> tuple[Bar, ...]:
    bars: list[Bar] = []
    for record in observations:
        if str(getattr(record, "finality", "FINAL")).upper() != "FINAL":
            continue
        opened = _parse(record.open_time)
        closed = _parse(record.close_time)
        open_q = Decimal(str(record.open_price)).quantize(Decimal("0.01"))
        high_q = Decimal(str(record.high_price)).quantize(Decimal("0.01"))
        low_q = Decimal(str(record.low_price)).quantize(Decimal("0.01"))
        close_q = Decimal(str(record.close_price)).quantize(Decimal("0.01"))
        bars.append(
            Bar(
                instrument_id=str(record.instrument_id),
                timeframe="M5",
                open_time=opened,
                close_time=closed,
                open=open_q,
                high=high_q,
                low=low_q,
                close=close_q,
                volume=Decimal(str(record.volume or "0")),
                provider=provider_id,
                finality=Finality.FINAL,
                source_timestamp=opened,
                quality_flags=frozenset({QualityFlag.COMPLETE}),
                provenance=ProvenanceKind.SOURCE_SLICE,
                source_ref=(
                    f"mt5:{record.source_identity}:{record.source_digest[:16]}:"
                    f"{_iso(opened)}"
                ),
            )
        )
    bars.sort(key=lambda bar: bar.open_time)
    return tuple(bars)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--provider-id", default="mt5_xauusd_pro")
    parser.add_argument("--instrument", default="XAUUSD")
    parser.add_argument("--max-history", type=int, default=512)
    parser.add_argument("--limit", type=int, default=200000)
    parser.add_argument("--receipt", default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    receipt: dict = {
        "contract": "BA601_HISTORICAL_SNAPSHOT_PUBLICATION_V1",
        "provider_id": args.provider_id,
        "instrument_id": args.instrument,
        "model_id": "XAU.GAME.L1_L2_L3.V1",
        "max_history": args.max_history,
        "dry_run": bool(args.dry_run),
        "status": "INIT",
    }
    url = (
        args.database_url
        or (os.environ.get("CEREBUS_DATABASE_URL") or "").strip()
        or (os.environ.get("FORGE_DATABASE_URL") or "").strip()
    )
    if not url:
        print("CEREBUS_DATABASE_URL is required", file=sys.stderr)
        return 2

    from app.forge.service.database import DatabaseRuntime

    runtime = DatabaseRuntime(url=url)
    if not runtime.connect():
        print(
            f"database unavailable: {runtime.status} ({runtime.last_error})",
            file=sys.stderr,
        )
        return 3
    try:
        observation_store = SqlObservationStore(runtime.connection, lock=runtime.lock)
        observations = observation_store.series_window(
            args.instrument,
            "M5",
            limit=args.limit,
            provider_id=args.provider_id,
        )
        if not observations:
            receipt["status"] = "NO_M5_OBSERVATIONS"
            text = json.dumps(receipt, indent=2, sort_keys=True)
            if args.receipt:
                Path(args.receipt).write_text(text + "\n", encoding="utf-8")
            print(text)
            return 4
        bars = _build_bars(observations, args.provider_id)
        if not bars:
            receipt["status"] = "NO_FINAL_M5_BARS"
            print(json.dumps(receipt, indent=2, sort_keys=True))
            return 4
        first_day = bars[0].open_time.astimezone(NY).date()
        last_close = bars[-1].close_time
        last_day = last_close.astimezone(NY).date()
        materializer = XauGameMaterializer()
        snapshot_store = (
            None
            if args.dry_run
            else SqlGovernedSnapshotStore(
                runtime.connection,
                lock=runtime.lock,
                max_history=max(1, int(args.max_history)),
            )
        )
        entries: list[dict] = []
        published = 0
        unavailable = 0
        day = first_day
        while day <= last_day:
            if day.weekday() < 5:
                cutoff = datetime.combine(day, time(8, 5), tzinfo=NY).astimezone(
                    timezone.utc
                )
                if cutoff <= last_close:
                    base = {
                        "cutoff": _iso(cutoff),
                        "cutoff_ny": cutoff.astimezone(NY).isoformat(),
                    }
                    try:
                        snapshot = materializer.materialize(
                            instrument_id=args.instrument,
                            bars=bars,
                            as_of=cutoff,
                        )
                    except MaterializationUnavailable as exc:
                        unavailable += 1
                        entries.append(
                            {
                                **base,
                                "status": "UNAVAILABLE",
                                "limitation": exc.limitation.value,
                                "detail": exc.detail,
                            }
                        )
                    except Exception as exc:  # observed refusal, never hidden
                        unavailable += 1
                        entries.append(
                            {
                                **base,
                                "status": "REFUSED",
                                "error": f"{type(exc).__name__}: {exc}",
                            }
                        )
                    else:
                        if snapshot_store is not None:
                            snapshot_store.publish(snapshot)
                        published += 1
                        entries.append(
                            {
                                **base,
                                "status": "MATERIALIZED",
                                "snapshot_id": snapshot.snapshot_id,
                                "snapshot_digest": snapshot.snapshot_digest,
                                "output_hash": snapshot.output_hash,
                                "as_of": snapshot.as_of,
                                "data_cutoff": snapshot.data_cutoff,
                                "model_state": snapshot.model_state,
                                "source_provenance": snapshot.source_provenance,
                                "input_bar_count": snapshot.input_bar_count,
                                "seed": snapshot.seed,
                                "structural_levels": list(snapshot.structural_levels),
                            }
                        )
            day += timedelta(days=1)
        receipt.update(
            {
                "status": "PUBLISHED" if not args.dry_run else "DRY_RUN",
                "m5_bars_read": len(bars),
                "first_m5_open": _iso(bars[0].open_time),
                "last_m5_close": _iso(last_close),
                "weekday_cutoffs": len(entries),
                "materialized": published,
                "unavailable": unavailable,
                "entries": entries,
            }
        )
        if snapshot_store is not None:
            resident = snapshot_store.history(args.instrument)
            receipt["resident_snapshots"] = len(resident)
            receipt["retention_state"] = (
                "ALL_RESIDENT" if len(resident) >= published else "TRUNCATED_BY_RETENTION"
            )
    finally:
        runtime.close()

    text = json.dumps(receipt, indent=2, sort_keys=True)
    if args.receipt:
        Path(args.receipt).parent.mkdir(parents=True, exist_ok=True)
        Path(args.receipt).write_text(text + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in receipt.items() if k != "entries"}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
