"""
High-cadence snapshot collector.

One Parquet file per city per UTC day. Rewriting a whole day on each append is
cheap at this size (a day is roughly 1,500 stations x 720 polls) and buys
idempotency for free: the natural key is (ts, city, station_id), so a restart
inside the same minute cannot double-count. Crash-safety comes from writing to
a temporary file and os.replace()-ing it onto the target: os.replace is atomic
within a filesystem, so a kill mid-write leaves either the old complete file
or the new complete file, never a truncated one.
"""

import argparse
import os
import time
from datetime import date, datetime, timezone

import pandas as pd

from velib import config, feeds

SNAPSHOT_DIR = config.DATA_DIR / "snapshots"
DEFAULT_INTERVAL_SECONDS = 120


def snapshot_path(city, day):
    return SNAPSHOT_DIR / city / f"{day.isoformat()}.parquet"


def append_snapshot(frame):
    """Append one poll's rows, de-duplicating on (ts, city, station_id).

    Grouped by (day, city) rather than day alone: a frame spanning both
    cities (or, e.g., a UTC-midnight rollover for both) must never mix one
    city's rows into the other's file.
    """
    if frame.empty:
        return None
    written = None
    for (day, city), part in frame.groupby([frame["ts"].dt.date, frame["city"]]):
        path = snapshot_path(city, day)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file():
            part = pd.concat([pd.read_parquet(path), part], ignore_index=True)
        part = part.drop_duplicates(subset=["ts", "city", "station_id"], keep="last")
        # Pass the canonical schema explicitly: Paris never populates
        # disabled_bikes/disabled_docks, so on a Paris-only day those columns
        # are all-null and pyarrow would infer them as null-typed rather than
        # int32. Without a fixed schema here, a later load_snapshots() concat
        # across days or cities then fails or silently coerces types.
        #
        # Write to a temp file in the same directory and os.replace() onto
        # the target rather than writing the path directly: to_parquet
        # truncates the destination before the new footer is flushed, so a
        # kill mid-write would otherwise destroy the whole day's history and
        # leave a truncated file that poisons every later append/read of it.
        tmp_path = path.with_suffix(f"{path.suffix}.tmp-{os.getpid()}")
        try:
            part.to_parquet(tmp_path, index=False, compression="zstd",
                             schema=feeds.snapshot_schema())
            os.replace(tmp_path, path)
        except BaseException:
            # Best-effort cleanup for an in-process failure (disk full,
            # serialization error, ...). A real SIGKILL/power loss can't run
            # this, but then the target file was never touched either way.
            tmp_path.unlink(missing_ok=True)
            raise
        written = path
    return written


def load_snapshots(city, start=None, end=None):
    directory = SNAPSHOT_DIR / city
    if not directory.is_dir():
        return pd.DataFrame(columns=list(feeds.SNAPSHOT_COLUMNS))
    parts = []
    for path in sorted(directory.glob("*.parquet")):
        day = date.fromisoformat(path.stem)
        if start and day < start:
            continue
        if end and day > end:
            continue
        parts.append(pd.read_parquet(path))
    if not parts:
        return pd.DataFrame(columns=list(feeds.SNAPSHOT_COLUMNS))
    return pd.concat(parts, ignore_index=True).sort_values(["station_id", "ts"])


def poll_once(cities=("paris", "lyon"), now=None, opener=None):
    """One poll of each city. A city that fails costs only that city."""
    now = now or datetime.now(timezone.utc)
    counts = {}
    for city in cities:
        try:
            frame = feeds.fetch_snapshot(city, now=now, opener=opener)
            append_snapshot(frame)
            counts[city] = len(frame)
        except Exception as exc:                      # noqa: BLE001 - keep polling
            print(f"{now:%Y-%m-%dT%H:%MZ} {city}: {type(exc).__name__}: {exc}",
                  flush=True)
            counts[city] = 0
    return counts


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--interval", type=int, default=DEFAULT_INTERVAL_SECONDS)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--cities", default="paris,lyon")
    args = parser.parse_args()
    cities = tuple(c.strip() for c in args.cities.split(",") if c.strip())
    while True:
        started = time.time()
        counts = poll_once(cities)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
        print(f"{stamp}  " + "  ".join(f"{c}={n}" for c, n in counts.items()),
              flush=True)
        if args.once:
            return
        # sleep to the next interval boundary rather than drifting by the runtime
        time.sleep(max(1, args.interval - (time.time() - started)))


if __name__ == "__main__":
    main()
