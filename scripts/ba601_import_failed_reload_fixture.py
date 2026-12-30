"""Import the explicitly labelled controlled BA-60.1 failed-Seed-Reload fixture.

The real operator MT5 archive contains valid Seed Reload sequences but no
completed break + qualifying revisit that fails recovery at the sampled
cutoffs.  This script imports a deterministic H1-only fixture under its own
clearly named provider id (``ba601_fixture_failed_reload``) so the browser
acceptance can show the failed Seed Reload scenario.  It never touches real
providers and never claims live or synthetic data is real.

Fixture (America/New_York H1 completed bars):
- D1-D3 seed: high 3640.00, low 3600.00, bull direction, 25% 3630.00,
  50% 3620.00, 68% 3612.80.
- First H1 bar of 2026-01-06 closes 3648.00 -> directional break.
- Second H1 bar touches 3635/3622 and closes 3622.00 -> qualifying revisit,
  below 3630.00 with no recovery close.
- Cutoff 2026-01-06T07:00:00Z: break and revisit recorded, reload NOT triggered.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.forge.service.gold_calendar import (  # noqa: E402
    H1_DELTA,
    NY,
    UTC,
    expected_h1_slots,
    expected_h1_slots_for_local_date,
)
from app.forge.service.observation_store import (  # noqa: E402
    ObservationRecord,
    SqlObservationStore,
    observation_identity,
)

PROVIDER_ID = "ba601_fixture_failed_reload"


def _ny(year: int, month: int, day: int, hour: int) -> datetime:
    return datetime(year, month, day, hour, tzinfo=NY).astimezone(UTC)


def build_records(provider_id: str = PROVIDER_ID) -> list[ObservationRecord]:
    d4 = expected_h1_slots_for_local_date(date(2026, 1, 6))
    break_slot, revisit_slot = d4[0], d4[1]
    cutoff = revisit_slot + H1_DELTA
    seed_start = _ny(2026, 1, 1, 18)

    def prices(slot: datetime) -> tuple[str, str, str, str]:
        if seed_start <= slot < break_slot:
            return ("3600.00", "3640.00", "3610.00", "3620.00")
        if slot == break_slot:
            return ("3635.00", "3650.00", "3640.00", "3648.00")
        if slot == revisit_slot:
            return ("3622.00", "3635.00", "3640.00", "3622.00")
        return ("4300.00", "4310.00", "4305.00", "4305.00")

    records: list[ObservationRecord] = []
    for slot in expected_h1_slots(datetime(2025, 10, 1, tzinfo=UTC), cutoff):
        low, high, open_, close = prices(slot)
        opened = slot.astimezone(UTC).isoformat().replace("+00:00", "Z")
        closed = (slot + H1_DELTA).astimezone(UTC).isoformat().replace("+00:00", "Z")
        identity = observation_identity(
            instrument_id="XAUUSD",
            provider_id=provider_id,
            timeframe="H1",
            open_time=opened,
            revision=1,
        )
        digest = hashlib.sha256(
            f"{provider_id}|H1|{opened}|{open_}|{high}|{low}|{close}".encode("utf-8")
        ).hexdigest()
        records.append(
            ObservationRecord(
                observation_id=identity,
                instrument_id="XAUUSD",
                provider_id=provider_id,
                timeframe="H1",
                open_time=opened,
                close_time=closed,
                open_price=open_,
                high_price=high,
                low_price=low,
                close_price=close,
                volume="0",
                finality="FINAL",
                revision=1,
                provenance_class="FIXTURE_REPLAY",
                source_identity="controlled-ba601-failed-seed-reload-fixture",
                source_digest=digest,
            )
        )
    return records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=None)
    parser.add_argument("--provider-id", default=PROVIDER_ID)
    parser.add_argument("--receipt", default=None)
    args = parser.parse_args(argv)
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
        print("database unavailable", file=sys.stderr)
        return 3
    try:
        records = build_records(args.provider_id)
        store = SqlObservationStore(runtime.connection, lock=runtime.lock)
        outcome = store.ingest_many(records, chunk_size=500)
    finally:
        runtime.close()
    receipt = {
        "contract": "BA601_CONTROLLED_FAILED_SEED_RELOAD_FIXTURE_V1",
        "provider_id": args.provider_id,
        "instrument_id": "XAUUSD",
        "timeframe": "H1",
        "provenance_class": "FIXTURE_REPLAY",
        "labelled_controlled_fixture": True,
        "cutoff": "2026-01-06T07:00:00Z",
        "records": len(records),
        "ingest": outcome,
    }
    text = json.dumps(receipt, indent=2, sort_keys=True)
    if args.receipt:
        Path(args.receipt).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
