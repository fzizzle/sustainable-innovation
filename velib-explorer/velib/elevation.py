"""
Per-station ground elevation, from the Open-Meteo elevation API.

Free, no key, batches of 100 coordinates. Verified working 2026-09-25:
  GET api.open-meteo.com/v1/elevation?latitude=48.86598&longitude=2.27572
  -> {"elevation":[66.0]}

Results are cached to Parquet and never re-fetched, so the app makes at most one
network call in its life.

Why this is here: Vélib' pays bonus minutes for returning bikes to about 130
uphill "altitude" stations. The stations that are chronically empty in both the
2020-21 and the Dec 2025 data sit on the eastern hills. This is the data needed to
test whether that is really about height.
"""

import json
import ssl
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pandas as pd

from velib import config

API = "https://api.open-meteo.com/v1/elevation"
UA = "SUSI-student-project/1.0 (ESILV coursework)"
CA_BUNDLE = config.RAW_DIR / "cacert.pem"

_CTX = None


def _ssl_context():
    """
    python.org framework builds ship no CA file until you run
    "Install Certificates.command", so verification fails out of the box on this
    machine. Reuse the bundle the collector already exported from the macOS
    keychain, or build one, rather than patching the interpreter.
    """
    global _CTX
    if _CTX is not None:
        return _CTX
    if not CA_BUNDLE.is_file():
        pem = b""
        for keychain in ("/System/Library/Keychains/SystemRootCertificates.keychain",
                         "/Library/Keychains/System.keychain"):
            try:
                pem += subprocess.run(
                    ["security", "find-certificate", "-a", "-p", keychain],
                    capture_output=True, timeout=60).stdout
            except (OSError, subprocess.SubprocessError):
                pass
        if b"BEGIN CERTIFICATE" in pem:
            CA_BUNDLE.parent.mkdir(parents=True, exist_ok=True)
            CA_BUNDLE.write_bytes(pem)
    _CTX = (ssl.create_default_context(cafile=str(CA_BUNDLE))
            if CA_BUNDLE.is_file() else ssl.create_default_context())
    return _CTX


def _default_opener(url, timeout=60):
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    return urllib.request.urlopen(request, timeout=timeout, context=_ssl_context())


RATE_LIMIT_BACKOFF = (5, 15, 45, 90)


def _get_batch(url, opener):
    """
    One request, retrying what is worth retrying.

    Two things actually happen here: Open-Meteo rate-limits the free tier (429),
    and this machine's DNS drops intermittently (URLError, Errno 8) — the same
    fault that cost the collector a snapshot. Both are transient; a 4xx that is
    not 429 is not.
    """
    last = None
    for attempt in range(len(RATE_LIMIT_BACKOFF) + 1):
        try:
            with opener(url, timeout=60) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 503):
                raise
            last = exc
            if attempt < len(RATE_LIMIT_BACKOFF):
                time.sleep(RATE_LIMIT_BACKOFF[attempt])
        except (urllib.error.URLError, TimeoutError, OSError,
                json.JSONDecodeError) as exc:
            last = exc
            if attempt < len(RATE_LIMIT_BACKOFF):
                time.sleep(RATE_LIMIT_BACKOFF[attempt])
    raise RuntimeError(f"elevation API unreachable after retries: {last}")


def _fetch_in_batches(coords, batch_size=100, opener=None, pause=1.5):
    """
    Yield one list of elevations per batch, so callers can persist as they go.

    Paced: the whole Vélib' network is ~15 batches, and firing those back to back
    trips Open-Meteo's free-tier rate limit.
    """
    opener = opener or _default_opener
    batches = [coords[i:i + batch_size] for i in range(0, len(coords), batch_size)]
    for index, batch in enumerate(batches):
        if not batch:
            continue
        if index:
            time.sleep(pause)
        lats = ",".join(f"{lat:.5f}" for lat, _ in batch)
        lons = ",".join(f"{lon:.5f}" for _, lon in batch)
        payload = _get_batch(f"{API}?latitude={lats}&longitude={lons}", opener)
        values = payload["elevation"]
        if len(values) != len(batch):
            raise RuntimeError(
                f"elevation API returned {len(values)} values for {len(batch)} points")
        yield [float(v) for v in values]


def fetch_elevations(coords, batch_size=100, opener=None, pause=1.5):
    """coords is a sequence of (lat, lon). Returns elevations in metres, in order."""
    out = []
    for values in _fetch_in_batches(coords, batch_size=batch_size, opener=opener,
                                    pause=pause):
        out.extend(values)
    return out


def load_or_fetch(stations, cache_path=None, opener=None):
    """
    Return station_key -> elevation_m, fetching only what the cache lacks.

    `stations` needs columns station_key, lat, lon.
    """
    cache_path = Path(cache_path or config.ELEVATION_PARQUET)
    wanted = (stations[["station_key", "lat", "lon"]]
              .dropna(subset=["lat", "lon"])
              .drop_duplicates("station_key"))

    if cache_path.is_file():
        cached = pd.read_parquet(cache_path)
    else:
        # build empty with real dtypes: an object-dtype elevation column survives
        # the concat below and silently breaks corr() and nlargest() downstream
        cached = pd.DataFrame({
            "station_key": pd.Series(dtype="object"),
            "lat": pd.Series(dtype="float64"),
            "lon": pd.Series(dtype="float64"),
            "elevation_m": pd.Series(dtype="float64"),
        })

    known = set(cached["station_key"])
    missing = wanted[~wanted["station_key"].isin(known)]

    if not missing.empty:
        coords = list(zip(missing["lat"], missing["lon"]))
        done = 0

        def save(values):
            """Persist what we have, so a mid-run failure costs only one batch."""
            nonlocal cached
            block = missing.iloc[done:done + len(values)].assign(elevation_m=values)
            cached = pd.concat([cached, block], ignore_index=True)
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cached.to_parquet(cache_path, index=False)

        for batch_values in _fetch_in_batches(coords, opener=opener):
            save(batch_values)
            done += len(batch_values)

    for column in ("lat", "lon", "elevation_m"):
        cached[column] = pd.to_numeric(cached[column], errors="coerce")
    return cached[cached["station_key"].isin(set(wanted["station_key"]))].reset_index(
        drop=True)
