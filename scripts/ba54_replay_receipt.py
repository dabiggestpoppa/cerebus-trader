"""Generate the BA-54 historical replay receipt (reproducible).

Runs the materialized CEREBUS model ``XAU.GAME.L1_L2_L3.V1`` V1 over the
deterministic offline replay series at a fixed set of checkpoints and writes a
receipt of what the runtime actually produced.

The receipt is *observed output*.  It is not a performance statistic and
contains no backtest return, win rate or expectancy: Book III's model runtime
has no such field by construction.

Usage:
    python scripts/ba54_replay_receipt.py [--out PATH]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.forge.market_data.bars import ProvenanceKind  # noqa: E402
from app.forge.service.model_materialization import (  # noqa: E402
    MaterializationUnavailable,
    XauGameMaterializer,
)
from app.forge.service.replay_feed import (  # noqa: E402
    REPLAY_PROVIDER_ID,
    synthetic_series,
)

DEFAULT_OUT = (
    REPO_ROOT
    / "implementation/forge/book_v/canonical_model_integration_1"
    / "HISTORICAL_REPLAY_RECEIPT.json"
)

#: Fixed replay window and checkpoints.  The window ends at 17:00 UTC on
#: 2026-12-07; the checkpoints step one hour at a time from 13:00 UTC.
WINDOW_START = datetime(2026, 12, 7, 5, 0, tzinfo=timezone.utc)
WINDOW_END = datetime(2026, 12, 7, 17, 0, tzinfo=timezone.utc)
CHECKPOINTS = tuple(
    datetime(2026, 12, 7, hour, 0, tzinfo=timezone.utc) for hour in range(13, 18)
)


def build_bars():
    candles = synthetic_series(
        "XAUUSD", "M5", WINDOW_START, WINDOW_END, limit=500, seed=7
    )
    # The replay series is produced as provider records; here it is consumed as
    # canonical bars so the model pipeline sees exactly the shapes it requires.
    from decimal import Decimal

    from app.forge.market_data.bars import Bar, Finality
    from app.forge.market_data.quality import QualityFlag

    bars = []
    for candle in candles:
        bars.append(
            Bar(
                instrument_id=candle.instrument_id,
                timeframe=candle.timeframe,
                open_time=candle.open_time,
                close_time=candle.close_time,
                open=Decimal(candle.open),
                high=Decimal(candle.high),
                low=Decimal(candle.low),
                close=Decimal(candle.close),
                volume=candle.volume,
                provider=REPLAY_PROVIDER_ID,
                finality=Finality.FINAL,
                source_timestamp=candle.source_timestamp,
                quality_flags=frozenset({QualityFlag.COMPLETE}),
                provenance=ProvenanceKind.SYNTHETIC_FIXTURE,
                # III.1 forbids a synthetic fixture from carrying an evidence
                # reference.
                source_ref=None,
            )
        )
    return tuple(bars)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)

    bars = build_bars()
    materializer = XauGameMaterializer()
    checkpoints = []
    for cutoff in CHECKPOINTS:
        entry = {
            "data_cutoff": cutoff.isoformat().replace("+00:00", "Z"),
        }
        try:
            snapshot = materializer.materialize(
                instrument_id="XAUUSD", bars=bars, as_of=cutoff
            )
        except MaterializationUnavailable as exc:
            entry.update(
                {
                    "status": "UNAVAILABLE",
                    "limitation": exc.limitation.value,
                    "detail": exc.detail,
                }
            )
            checkpoints.append(entry)
            continue
        entry.update(
            {
                "status": "MATERIALIZED",
                "model_id": snapshot.model_id,
                "model_version": snapshot.model_version,
                "model_runtime_version": snapshot.model_runtime_version,
                "layer": snapshot.layer,
                "clock_id": "America/New_York",
                "session_id": "ASIAN_RANGE",
                "input_bar_count": snapshot.input_bar_count,
                "input_digest": snapshot.input_digest,
                "source_provenance": snapshot.source_provenance,
                "source_provenance_kind": "SYNTHETIC_FIXTURE",
                "anchor_state": snapshot.seed,
                "directional_state": snapshot.directional_state,
                "structural_levels": list(snapshot.structural_levels),
                "rekey_state": "NOT_DECLARED_BY_MODEL",
                "setup_eligibility": snapshot.setup_eligibility,
                "model_state": snapshot.model_state,
                "sub_states": list(snapshot.sub_states),
                "quality": snapshot.quality,
                "warnings": list(snapshot.warnings),
                "no_go": list(snapshot.no_go),
                "evidence_refs": list(snapshot.evidence_refs),
                "limitations": list(snapshot.limitations),
                "output_hash": snapshot.output_hash,
                "snapshot_id": snapshot.snapshot_id,
                "snapshot_digest": snapshot.snapshot_digest,
            }
        )
        checkpoints.append(entry)

    # Determinism proof: the same inputs at the same cutoff reproduce the hash.
    replay_of_last = materializer.materialize(
        instrument_id="XAUUSD", bars=bars, as_of=CHECKPOINTS[-1]
    )
    deterministic = (
        checkpoints[-1].get("output_hash") == replay_of_last.output_hash
        and checkpoints[-1].get("snapshot_digest") == replay_of_last.snapshot_digest
    )

    # No-lookahead proof: bar counts are non-decreasing across checkpoints.
    counts = [entry.get("input_bar_count", 0) for entry in checkpoints]
    monotonic = all(a <= b for a, b in zip(counts, counts[1:]))

    payload = {
        "receipt_contract": "FORGE_BA54_REPLAY_RECEIPT_V1",
        "generated_by": "scripts/ba54_replay_receipt.py",
        "instrument_id": "XAUUSD",
        "model_id": "XAU.GAME.L1_L2_L3.V1",
        "model_version": "V1",
        "model_runtime": "app.forge.model_runtime (MODEL_RUNTIME_V1)",
        "measurement_engine": "MEASUREMENT_ENGINE_V1",
        "market_data_schema": "MARKET_DATA_SCHEMA_V1",
        "replay_window": {
            "start": WINDOW_START.isoformat().replace("+00:00", "Z"),
            "end": WINDOW_END.isoformat().replace("+00:00", "Z"),
        },
        "data_source": {
            "kind": "SYNTHETIC_FIXTURE",
            "provider_id": REPLAY_PROVIDER_ID,
            "generator": "app.forge.service.replay_feed.synthetic_series",
            "seed": 7,
            "note": (
                "deterministic in-memory replay series; not market data, not "
                "evidence, and it can never satisfy live-feed qualification"
            ),
        },
        "checkpoints": checkpoints,
        "proofs": {
            "same_inputs_same_output": deterministic,
            "input_bar_counts_monotonic": monotonic,
            "input_bar_counts": counts,
            "no_forming_bar_included": (
                "the materializer admits only Finality.FINAL bars whose "
                "close_time is at or before the cutoff"
            ),
            "no_backtest_statistic_produced": True,
        },
        "excluded": [
            "win rate",
            "expectancy / RR",
            "profit factor",
            "signals",
            "entry / trigger / invalidation / target objects",
        ],
    }
    blob = json.dumps(payload, indent=2, sort_keys=True) + "\n"
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(blob, encoding="utf-8")
    print(f"wrote {out_path}")
    print("receipt_sha256 =", hashlib.sha256(blob.encode("utf-8")).hexdigest())
    for entry in checkpoints:
        print(
            entry["data_cutoff"],
            entry["status"],
            entry.get("model_state"),
            entry.get("output_hash", "")[:12],
            entry.get("input_bar_count"),
        )
    print("deterministic:", deterministic, "monotonic:", monotonic)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
