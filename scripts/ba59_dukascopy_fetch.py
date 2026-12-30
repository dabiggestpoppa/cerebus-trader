"""BA-59 Dukascopy XAUUSD historical data downloader (bounded, resumable).

Source: Dukascopy public historical datafeed (free historical data pages):
  https://www.dukascopy.com/swiss/english/marketwatch/historical/
  https://datafeed.dukascopy.com/datafeed/<INSTRUMENT>/<Y>/<M0>/<D>/BID_candles_min_1.bi5

The feed publishes LZMA-compressed ``.bi5`` candle partitions:
  M1 -> one file per UTC day   (offsets in seconds from 00:00 UTC)
  H1 -> one file per UTC month (offsets in seconds from the 1st, 00:00 UTC)
  D1 -> one file per UTC year  (offsets in seconds from Jan 1, 00:00 UTC)
Each 24-byte big-endian record is: offset(u32), open, close, low, high,
volume(float32); prices are integers scaled by 1000 for XAUUSD (0.001).

Terms: Dukascopy historical data is provided for personal/analytical use and
must not be redistributed.  Raw files and decoded observations are stored
outside the Git repository (``--cache-dir``), never committed.

Network behaviour: IPv4 only, bounded retries with exponential backoff, a
small bounded worker pool, and per-partition resumable state in
``<cache-dir>/manifest.json``.  Re-running the same command skips every
partition already stored.  A partition that still fails after its retry
budget is recorded ``FAILED`` and the run continues; re-run to resume.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import lzma
import socket
import struct
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

BASE = "https://datafeed.dukascopy.com/datafeed"
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ba59-dukascopy-fetch/1.0"

#: Instrument price scaling for the bi5 integer price fields.
PRICE_SCALE = {"XAUUSD": Decimal("1000")}

TF_LAYOUT = {
    "M1": ("day", "min_1"),
    "H1": ("month", "hour_1"),
    "D1": ("year", "day_1"),
}

RECORD = struct.Struct(">Iiiiif")
RECORD_SIZE = 24


class FetchFailed(RuntimeError):
    """A partition could not be fetched within the bounded retry budget."""


@dataclass(frozen=True)
class Bar:
    open_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    active: bool


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def partition_start(part: str, moment: date) -> datetime:
    if part == "day":
        return datetime(moment.year, moment.month, moment.day, tzinfo=timezone.utc)
    if part == "month":
        return datetime(moment.year, moment.month, 1, tzinfo=timezone.utc)
    if part == "year":
        return datetime(moment.year, 1, 1, tzinfo=timezone.utc)
    raise ValueError(part)


def partition_key(timeframe: str, day: date) -> str:
    layout = TF_LAYOUT[timeframe][0]
    if layout == "day":
        return day.strftime("%Y-%m-%d")
    if layout == "month":
        return day.strftime("%Y-%m")
    return day.strftime("%Y")


def partition_url(instrument: str, timeframe: str, day: date) -> str:
    layout, suffix = TF_LAYOUT[timeframe]
    if layout == "day":
        return f"{BASE}/{instrument}/{day:%Y}/{(day.month - 1):02d}/{day:%d}/BID_candles_{suffix}.bi5"
    if layout == "month":
        return f"{BASE}/{instrument}/{day:%Y}/{(day.month - 1):02d}/BID_candles_{suffix}.bi5"
    return f"{BASE}/{instrument}/{day:%Y}/BID_candles_{suffix}.bi5"


def partitions(timeframe: str, start: date, end: date) -> list[tuple[str, date]]:
    """Distinct partitions covering [start, end] inclusive (UTC dates)."""
    seen: dict[str, date] = {}
    cursor = start
    while cursor <= end:
        key = partition_key(timeframe, cursor)
        if key not in seen:
            seen[key] = cursor
        cursor += timedelta(days=1)
    return list(seen.items())


def _prefer_ipv4() -> None:
    """Force IPv4 resolution (the datafeed hostname has flaky IPv6)."""

    original = socket.getaddrinfo

    def ipv4_only(host, port, family=0, type=0, proto=0, flags=0):  # type: ignore[no-untyped-def]
        return original(host, port, socket.AF_INET, type, proto, flags)

    if not getattr(socket, "_ba59_ipv4", False):
        socket.getaddrinfo = ipv4_only  # type: ignore[assignment]
        socket._ba59_ipv4 = True  # type: ignore[attr-defined]


class Fetcher:
    """Bounded retry fetcher with cached raw partitions and a resumable manifest."""

    def __init__(
        self,
        cache_dir: Path,
        *,
        max_attempts: int = 7,
        timeout: float = 10.0,
        min_interval: float = 0.1,
        sleep=time.sleep,
    ) -> None:
        _prefer_ipv4()
        self.cache_dir = Path(cache_dir)
        self.raw_dir = self.cache_dir / "raw"
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.cache_dir / "manifest.json"
        self.max_attempts = max_attempts
        self.timeout = timeout
        self.min_interval = min_interval
        self._sleep = sleep
        self._last_request = 0.0
        self._lock = threading.Lock()
        self.manifest: dict = self._load_manifest()

    def _load_manifest(self) -> dict:
        if self.manifest_path.exists():
            try:
                return json.loads(self.manifest_path.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                return {"partitions": {}}
        return {"partitions": {}}

    def save(self) -> None:
        with self._lock:
            tmp = self.manifest_path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(self.manifest, indent=2, sort_keys=True), encoding="utf-8"
            )
            tmp.replace(self.manifest_path)

    def _raw_path(self, instrument: str, timeframe: str, key: str) -> Path:
        return self.raw_dir / instrument / timeframe / f"{key}.bi5"

    @staticmethod
    def _valid_raw(body: bytes) -> bool:
        return len(body) > 0 and not body.startswith((b"<html", b'{"error"'))

    def fetch_partition(
        self, instrument: str, timeframe: str, key: str, day: date
    ) -> dict:
        full_key = f"{instrument}:{timeframe}:{key}"
        existing = self.manifest.get("partitions", {}).get(full_key)
        raw_path = self._raw_path(instrument, timeframe, key)
        if existing and existing.get("status") in {"OK", "EMPTY"}:
            if existing.get("status") == "EMPTY" and not existing.get("raw_sha256"):
                return existing
            if existing.get("status") == "OK" and raw_path.exists():
                if (
                    hashlib.sha256(raw_path.read_bytes()).hexdigest()
                    == existing.get("raw_sha256")
                ):
                    return existing
        if raw_path.exists():
            cached = raw_path.read_bytes()
            if self._valid_raw(cached):
                entry = {
                    "status": "OK",
                    "url": partition_url(instrument, timeframe, day),
                    "raw_bytes": len(cached),
                    "raw_sha256": hashlib.sha256(cached).hexdigest(),
                    "attempts": 0,
                    "source": "cache",
                }
                with self._lock:
                    self.manifest.setdefault("partitions", {})[full_key] = entry
                self.save()
                return entry
        url = partition_url(instrument, timeframe, day)
        last_error = "no attempt"
        for attempt in range(1, self.max_attempts + 1):
            with self._lock:
                wait = self.min_interval - (time.monotonic() - self._last_request)
                if wait > 0:
                    self._sleep(wait)
                self._last_request = time.monotonic()
            request = urllib.request.Request(
                url, headers={"User-Agent": USER_AGENT, "Accept": "*/*"}
            )
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as resp:
                    body = resp.read()
                    status = resp.status
                if status == 200 and len(body) == 0:
                    entry = {
                        "status": "EMPTY",
                        "url": url,
                        "http_status": 200,
                        "raw_bytes": 0,
                        "raw_sha256": None,
                        "attempts": attempt,
                    }
                    with self._lock:
                        self.manifest.setdefault("partitions", {})[full_key] = entry
                    self.save()
                    return entry
                if status == 200 and self._valid_raw(body):
                    raw_path.parent.mkdir(parents=True, exist_ok=True)
                    raw_path.write_bytes(body)
                    entry = {
                        "status": "OK",
                        "url": url,
                        "http_status": 200,
                        "raw_bytes": len(body),
                        "raw_sha256": hashlib.sha256(body).hexdigest(),
                        "attempts": attempt,
                    }
                    with self._lock:
                        self.manifest.setdefault("partitions", {})[full_key] = entry
                    self.save()
                    return entry
                last_error = f"HTTP {status} unexpected body"
            except urllib.error.HTTPError as exc:
                if exc.code == 404:
                    entry = {
                        "status": "EMPTY",
                        "url": url,
                        "http_status": 404,
                        "raw_bytes": 0,
                        "raw_sha256": None,
                        "attempts": attempt,
                    }
                    with self._lock:
                        self.manifest.setdefault("partitions", {})[full_key] = entry
                    self.save()
                    return entry
                last_error = f"HTTP {exc.code}"
            except Exception as exc:  # noqa: BLE001 - network errors are retried
                last_error = f"{type(exc).__name__}: {exc}"
            if attempt == self.max_attempts:
                break
            self._sleep(min(0.5 * (1.5 ** (attempt - 1)), 3.0))
        entry = {
            "status": "FAILED",
            "url": url,
            "error": last_error,
            "attempts": self.max_attempts,
        }
        with self._lock:
            self.manifest.setdefault("partitions", {})[full_key] = entry
        self.save()
        raise FetchFailed(f"{url}: {last_error}")


def decode_bi5(body: bytes, part_start: datetime, price_scale: Decimal) -> list[Bar]:
    """Decode one raw LZMA bi5 partition into bars (no filtering)."""
    raw = lzma.decompress(body)
    if len(raw) % RECORD_SIZE != 0:
        raise ValueError(f"decoded length {len(raw)} is not a multiple of {RECORD_SIZE}")
    bars: list[Bar] = []
    base = part_start
    for offset in range(0, len(raw), RECORD_SIZE):
        seconds, o, c, low, high, volume = RECORD.unpack_from(raw, offset)
        open_time = base + timedelta(seconds=seconds)
        open_p = Decimal(o) / price_scale
        close_p = Decimal(c) / price_scale
        low_p = Decimal(low) / price_scale
        high_p = Decimal(high) / price_scale
        vol = Decimal(f"{volume:.6f}")
        active = not (
            vol == 0
            and open_p == high_p == low_p == close_p
            and open_p == close_p
        )
        bars.append(
            Bar(
                open_time=open_time,
                open=open_p,
                high=high_p,
                low=low_p,
                close=close_p,
                volume=vol,
                active=active,
            )
        )
    return bars


def bar_to_row(bar: Bar) -> dict:
    return {
        "open_time": _iso(bar.open_time),
        "open": format(bar.open, "f"),
        "high": format(bar.high, "f"),
        "low": format(bar.low, "f"),
        "close": format(bar.close, "f"),
        "volume": format(bar.volume, "f"),
    }


def load_series(
    fetcher: Fetcher,
    instrument: str,
    timeframe: str,
    start: date,
    end: date,
    *,
    keep_inactive: bool = False,
    workers: int = 1,
    progress: bool = False,
) -> list[Bar]:
    """Fetch/decode all partitions and return bars sorted, deduplicated."""
    scale = PRICE_SCALE[instrument]
    layout = TF_LAYOUT[timeframe][0]
    todo = partitions(timeframe, start, end)
    entries: dict[str, dict] = {}
    failures: list[str] = []

    def work(item: tuple[str, date]) -> tuple[str, date, dict | None]:
        key, day = item
        try:
            return key, day, fetcher.fetch_partition(instrument, timeframe, key, day)
        except FetchFailed:
            return key, day, None

    if workers <= 1:
        results = [work(item) for item in todo]
    else:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(work, todo))
    done = 0
    for key, day, entry in results:
        done += 1
        if entry is None:
            failures.append(key)
        else:
            entries[key] = entry
        if progress and (done % 25 == 0 or done == len(todo)):
            print(f"  fetched {done}/{len(todo)} partitions (failed {len(failures)})", file=sys.stderr, flush=True)

    by_open: dict[datetime, Bar] = {}
    for key, day in todo:
        entry = entries.get(key)
        if entry is None or entry.get("status") != "OK":
            continue
        raw_path = fetcher._raw_path(instrument, timeframe, key)
        decoded = decode_bi5(
            raw_path.read_bytes(),
            partition_start(layout, day),
            scale,
        )
        for bar in decoded:
            if bar.open_time.date() < start or bar.open_time.date() > end:
                continue
            if not keep_inactive and not bar.active:
                continue
            by_open[bar.open_time] = bar
    if failures:
        print(f"  FAILED partitions: {failures}", file=sys.stderr, flush=True)
    return [by_open[key] for key in sorted(by_open)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instrument", default="XAUUSD")
    parser.add_argument("--timeframe", choices=sorted(TF_LAYOUT), required=True)
    parser.add_argument("--start", required=True, help="UTC date YYYY-MM-DD (inclusive)")
    parser.add_argument("--end", required=True, help="UTC date YYYY-MM-DD (inclusive)")
    parser.add_argument(
        "--cache-dir",
        required=True,
        help="Raw cache and manifest directory (outside Git)",
    )
    parser.add_argument("--out-csv", help="Optional decoded CSV path")
    parser.add_argument("--keep-inactive", action="store_true")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--progress", action="store_true")
    args = parser.parse_args(argv)

    start = date.fromisoformat(args.start)
    end = date.fromisoformat(args.end)
    fetcher = Fetcher(Path(args.cache_dir))
    print(
        f"fetching {args.instrument} {args.timeframe} {args.start}..{args.end} "
        f"({len(partitions(args.timeframe, start, end))} partitions)",
        file=sys.stderr,
        flush=True,
    )
    bars = load_series(
        fetcher,
        args.instrument,
        args.timeframe,
        start,
        end,
        keep_inactive=args.keep_inactive,
        workers=args.workers,
        progress=args.progress,
    )
    digest = hashlib.sha256(
        "\n".join(json.dumps(bar_to_row(bar), sort_keys=True) for bar in bars).encode(
            "utf-8"
        )
    ).hexdigest()
    summary = {
        "instrument": args.instrument,
        "timeframe": args.timeframe,
        "start": args.start,
        "end": args.end,
        "bars": len(bars),
        "first_open": _iso(bars[0].open_time) if bars else None,
        "last_open": _iso(bars[-1].open_time) if bars else None,
        "bars_sha256": digest,
    }
    print(json.dumps(summary, indent=2))
    if args.out_csv:
        out = Path(args.out_csv)
        out.parent.mkdir(parents=True, exist_ok=True)
        lines = ["open_time,open,high,low,close,volume"]
        for bar in bars:
            row = bar_to_row(bar)
            lines.append(
                f"{row['open_time']},{row['open']},{row['high']},{row['low']},{row['close']},{row['volume']}"
            )
        out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
