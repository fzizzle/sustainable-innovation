"""
High-cadence snapshot collector.

One Parquet file per city per UTC day. Rewriting a whole day on each append is
cheap at this size (a day is roughly 1,500 stations x 720 polls) and buys
idempotency for free: the natural key is (ts, city, station_id), so a restart
inside the same minute cannot double-count. Crash-safety comes from writing to
a temporary file and os.replace()-ing it onto the target: os.replace is atomic
within a filesystem, so a kill mid-write leaves either the old complete file
or the new complete file, never a truncated one.

The collector runs as its own detached process, independent of the Streamlit
app and of any terminal:

    python3 -m velib.poller start     # begin collecting, in the background
    python3 -m velib.poller status
    python3 -m velib.poller stop      # the only thing that ends it

Refreshing the browser, restarting Streamlit or closing the terminal leaves it
running. It does not survive a reboot: start it again afterwards.
"""

import argparse
import os
import signal
import subprocess
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from velib import config, feeds

SNAPSHOT_DIR = config.DATA_DIR / "snapshots"
# 60s is as fast as is useful: the GBFS feeds refresh about once a minute.
DEFAULT_INTERVAL_SECONDS = 60
DEFAULT_CITIES = ("paris", "lyon")

PID_FILE = config.APP_ROOT / "poller.pid"
LOG_FILE = config.APP_ROOT / "poller.log"
# What a collector's command line contains. A pid file alone proves nothing —
# the process may have died and the OS reused its number — so running_pid()
# also requires this.
PROCESS_MARKER = "velib.poller"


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


def poll_once(cities=DEFAULT_CITIES, now=None, opener=None):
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


def run(interval=DEFAULT_INTERVAL_SECONDS, cities=DEFAULT_CITIES, once=False):
    """The polling loop itself, in the foreground."""
    # stop() sends SIGTERM. Turn it into a normal exit so a write in progress
    # unwinds through append_snapshot's cleanup instead of leaving a temp file.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    while True:
        started = time.time()
        counts = poll_once(cities)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
        print(f"{stamp}  " + "  ".join(f"{c}={n}" for c, n in counts.items()),
              flush=True)
        if once:
            return
        # sleep to the next interval boundary rather than drifting by the runtime
        time.sleep(max(1, interval - (time.time() - started)))


# --------------------------------------------------------------------------- #
# Collector control. The app and the CLI both go through these, so there is one
# collector no matter who started it.
# --------------------------------------------------------------------------- #

def _alive(pid):
    try:
        # Reap it if it is our own finished child; otherwise a zombie would
        # still answer the signal-0 probe below.
        os.waitpid(pid, os.WNOHANG)
    except (ChildProcessError, OSError):
        pass
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _command_line(pid):
    """A process's command line, or None if it cannot be read."""
    cmdline = Path(f"/proc/{pid}/cmdline")
    if cmdline.parent.parent.is_dir():
        try:
            return cmdline.read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            return None
    try:
        # No /proc (macOS).
        return subprocess.run(["ps", "-o", "command=", "-p", str(pid)],
                              capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None


def _is_collector(pid):
    if not _alive(pid):
        return False
    return PROCESS_MARKER in (_command_line(pid) or "")


def running_pid():
    """The collector's pid, or None if it is not running."""
    try:
        pid = int(PID_FILE.read_text().strip())
    except (OSError, ValueError):
        return None
    return pid if _is_collector(pid) else None


def start(interval=DEFAULT_INTERVAL_SECONDS, cities=DEFAULT_CITIES, command=None):
    """Start the collector in the background and return its pid.

    A no-op returning the existing pid if one is already running. The process
    gets its own session, so it outlives whatever launched it.
    """
    pid = running_pid()
    if pid is not None:
        return pid
    if command is None:
        command = [sys.executable, "-m", "velib.poller", "run",
                   "--interval", str(interval), "--cities", ",".join(cities)]
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_FILE, "ab") as log:
        process = subprocess.Popen(
            command, cwd=config.APP_ROOT, stdin=subprocess.DEVNULL,
            stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    PID_FILE.write_text(f"{process.pid}\n")
    return process.pid


def stop(timeout=10):
    """Stop the collector. Returns True if one was running."""
    pid = running_pid()
    if pid is None:
        PID_FILE.unlink(missing_ok=True)
        return False
    os.kill(pid, signal.SIGTERM)
    deadline = time.time() + timeout
    while _alive(pid) and time.time() < deadline:
        time.sleep(0.05)
    if _alive(pid):
        os.kill(pid, signal.SIGKILL)
        while _alive(pid):
            time.sleep(0.05)
    PID_FILE.unlink(missing_ok=True)
    return True


def collection_status():
    """Whether the collector is running and what it has put on disk.

    last_poll is the newest poll time in the data itself, i.e. the last
    *successful* poll: a collector that is alive but failing shows up as an old
    last_poll. It is read from the data rather than the files' modification
    times, which on a fresh clone or a hosted deploy are all the checkout time.
    """
    pid = running_pid()
    files = sorted(SNAPSHOT_DIR.glob("*/*.parquet")) if SNAPSHOT_DIR.is_dir() else []
    status = {"running": pid is not None, "pid": pid, "last_poll": None,
              "since": None, "latest_day": None, "polls_latest_day": 0}
    if not files:
        return status
    days = [date.fromisoformat(f.stem) for f in files]
    latest = max(days)
    polls = [pq.read_table(f, columns=["ts"]).column("ts").unique().to_pandas()
             for f, day in zip(files, days) if day == latest]
    status["last_poll"] = max(p.max() for p in polls if len(p)).to_pydatetime()
    status["since"] = min(days)
    status["latest_day"] = latest
    status["polls_latest_day"] = max(len(p) for p in polls)
    return status


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", nargs="?", default="run",
                        choices=("run", "start", "stop", "status"),
                        help="run = poll in the foreground (default); start/stop/"
                             "status control the background collector")
    parser.add_argument("--interval", type=int, default=DEFAULT_INTERVAL_SECONDS)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--cities", default=",".join(DEFAULT_CITIES))
    args = parser.parse_args()
    cities = tuple(c.strip() for c in args.cities.split(",") if c.strip())
    if args.command == "run":
        run(args.interval, cities, once=args.once)
    elif args.command == "start":
        already = running_pid()
        pid = start(args.interval, cities)
        print(f"collector already running (pid {pid})" if already
              else f"collector started (pid {pid}), logging to {LOG_FILE}")
    elif args.command == "stop":
        print("collector stopped" if stop() else "collector was not running")
    else:
        status = collection_status()
        state = f"running (pid {status['pid']})" if status["running"] else "stopped"
        if status["last_poll"] is None:
            print(f"collector {state}; nothing collected yet")
        else:
            print(f"collector {state}; last poll "
                  f"{status['last_poll']:%Y-%m-%d %H:%M:%S} UTC; "
                  f"{status['polls_latest_day']} polls on {status['latest_day']}; "
                  f"collecting since {status['since']}")


if __name__ == "__main__":
    main()
