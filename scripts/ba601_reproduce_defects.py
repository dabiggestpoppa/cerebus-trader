"""BA-60.1 independent defect reproducer (Defect A and Defect B).

The operator archive's supplied ``reproduce_ba60.py`` was not present on disk;
this script reproduces the same two defects from the review description using
the repository's deterministic Gold engine and calendar, without external data.

Run from the repository root:
    python scripts/ba601_reproduce_defects.py [--output PATH]
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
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
    expected_asian_session_slots,
    expected_h1_slots,
    expected_h1_slots_for_local_date,
    expected_trading_days,
)
from app.forge.service.gold_structure import compute_gold_structure  # noqa: E402


@dataclass(frozen=True)
class Rec:
    provider_id: str
    timeframe: str
    open_time: datetime
    close_time: datetime
    open_price: str
    high_price: str
    low_price: str
    close_price: str


def ny(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=NY).astimezone(UTC)


def record(slot: datetime, low, high, open_, close, provider: str = "dukascopy") -> Rec:
    low_d, high_d = Decimal(str(low)), Decimal(str(high))
    if low_d > high_d:
        low_d, high_d = high_d, low_d
    return Rec(
        provider_id=provider,
        timeframe="H1",
        open_time=slot.astimezone(UTC),
        close_time=(slot + H1_DELTA).astimezone(UTC),
        open_price=format(Decimal(str(open_)), "f"),
        high_price=format(high_d, "f"),
        low_price=format(low_d, "f"),
        close_price=format(Decimal(str(close)), "f"),
    )


def make_series(start: datetime, end: datetime, slot_fn) -> list[Rec]:
    out: list[Rec] = []
    for slot in expected_h1_slots(start, end):
        low, high, open_, close = slot_fn(slot)
        out.append(record(slot, low, high, open_, close))
    return out


def reproduce_defect_a() -> dict:
    """H1 L1 rekey pattern + M5 required must not claim M5 confirmation."""
    target_date = date(2026, 1, 9)
    target_slots = set(expected_asian_session_slots(target_date))
    pattern_slot = ny(2026, 1, 9, 10)
    cutoff = pattern_slot + H1_DELTA

    def slot_fn(slot):
        if slot in target_slots:
            return "100.00", "140.00", "120.00", "120.00"
        if slot == pattern_slot:
            return "130.00", "156.00", "150.00", "148.00"
        return "4300.00", "4310.00", "4305.00", "4305.00"

    records = make_series(datetime(2025, 10, 1, tzinfo=UTC), cutoff, slot_fn)
    structure = compute_gold_structure(
        records,
        cutoff=cutoff,
        provider="dukascopy",
        available_providers=("dukascopy",),
    )
    l1 = structure["layers"]["L1"]
    rekey = (structure["layers"]["L3"].get("rekey")) or {}
    return {
        "cutoff": cutoff.isoformat().replace("+00:00", "Z"),
        "l1_status": l1.get("status"),
        "l1_tier": l1.get("tier"),
        "l1_setup": l1.get("setup"),
        "l1_action": l1.get("action"),
        "l1_m5_required_for_action": l1.get("m5_required_for_action"),
        "rekey_state": rekey.get("state"),
        "rekey_source_state": rekey.get("source_state"),
        "rekey_structural_state": rekey.get("structural_state"),
        "rekey_required_confirmation_timeframe": rekey.get(
            "required_confirmation_timeframe"
        ),
        "rekey_confirmation_status": rekey.get("confirmation_status"),
        "rekey_entry_eligibility": rekey.get("entry_eligibility"),
        "defect_a_present": bool(
            l1.get("m5_required_for_action") is True
            and rekey.get("state") == "CONFIRMED"
        ),
    }


def reproduce_defect_b() -> dict:
    """Break close 3648 must not satisfy recovery after a later revisit close 3622."""
    d4_slots = expected_h1_slots_for_local_date(date(2026, 1, 6))
    break_slot, revisit_slot = d4_slots[0], d4_slots[1]
    cutoff = revisit_slot + H1_DELTA
    seed_window_start = ny(2026, 1, 1, 18)

    def slot_fn(slot):
        if seed_window_start <= slot < d4_slots[0]:
            return "3600.00", "3640.00", "3610.00", "3620.00"
        if slot == break_slot:
            # D4 first bar closes above seed high 3640: directional break 3648.
            return "3635.00", "3650.00", "3640.00", "3648.00"
        if slot == revisit_slot:
            # Revisit touches 25-50 region 3620-3630 but closes at 3622.
            return "3622.00", "3635.00", "3640.00", "3622.00"
        return "4300.00", "4310.00", "4305.00", "4305.00"

    records = make_series(datetime(2025, 10, 1, tzinfo=UTC), cutoff, slot_fn)
    structure = compute_gold_structure(
        records,
        cutoff=cutoff,
        provider="dukascopy",
        available_providers=("dukascopy",),
    )
    l3 = structure["layers"]["L3"]
    seed = l3["seed"]
    return {
        "cutoff": cutoff.isoformat().replace("+00:00", "Z"),
        "seed_high": seed.get("high"),
        "seed_low": seed.get("low"),
        "seed_direction": seed.get("direction"),
        "seed_rekey_25": seed.get("rekey_25"),
        "seed_rekey_50": seed.get("rekey_50"),
        "seed_break_triggered": seed.get("break_triggered"),
        "seed_reload_visited": seed.get("reload_visited"),
        "seed_reload_triggered": seed.get("reload_triggered"),
        "l3_setup": l3.get("setup"),
        "l3_rekey_state": (l3.get("rekey") or {}).get("state"),
        "l3_rekey_source_state": (l3.get("rekey") or {}).get("source_state"),
        "break_close": "3648.00",
        "revisit_close": "3622.00",
        "recovery_required_above": "3630.00",
        "defect_b_present": bool(
            seed.get("break_triggered") is True
            and seed.get("reload_triggered") is True
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=None)
    args = parser.parse_args(argv)
    result = {
        "contract": "BA601_INDEPENDENT_REPRODUCER_V1",
        "defect_a": reproduce_defect_a(),
        "defect_b": reproduce_defect_b(),
    }
    text = json.dumps(result, indent=2, sort_keys=True)
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
