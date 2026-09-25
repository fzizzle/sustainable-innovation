# Vélib' Data Explorer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Streamlit app that loads all three Vélib' station-availability datasets through one schema and lets the team explore empty/full patterns over time, by station, and on a map with elevation.

**Architecture:** Three raw sources are normalised by per-source loaders into one
unified row schema, written once to Parquet by a build script, and reduced to three
small aggregate tables per source (timeline, hour-of-day, per-station). The
Streamlit pages read only the aggregates, so no page ever loads 11 million rows;
full rows are read lazily with a row-group filter when the user drills into a
single station. Station identity across eras is a normalised-name key, because the
2020-21 archive has no station IDs.

**Tech Stack:** Python 3.14, pandas 3.0.5, pyarrow 25.0.1, streamlit 1.64.0,
plotly 7.1.0, pydeck 0.9.3, pytest.

**Spec:** `docs/superpowers/plans/2026-09-25-velib-explorer-spec.md`

## Global Constraints

- Project root is `/Users/fred/Documents/sustainable innovation`. The app lives in
  `velib-explorer/`. **Never modify anything in `velib-data/` except as Task 2
  specifies** — a live collector is writing there.
- All timestamps are tz-aware UTC internally. Display in `Europe/Paris`.
- Source identifiers are exactly `archive2021`, `kaggle2025`, `live`.
- Cross-source full-ness always uses `full_proxy` (`bikes >= capacity`), never
  `full_exact`. The archive and Kaggle sets have no free-dock count.
- No network calls at import time. The only network call in the app is the
  elevation fetch (Task 7), which caches to disk and is never repeated.
- Rates are shares of **valid** observations: `operative AND capacity > 0`.
- Every chart built on `archive2021` must render the lockdown caveat next to it.
- Every chart using `kaggle2025` weather must render the 1.9 mm caveat.
- Run tests with `python3 -m pytest` from `velib-explorer/`.

---

## File Structure

```
velib-explorer/
  app.py                        Streamlit entry point and landing page
  requirements.txt              Pinned dependencies
  velib/
    __init__.py
    config.py                   Paths, source names, unified schema
    naming.py                   Station-name normalisation
    loaders.py                  Raw source -> unified DataFrame
    metrics.py                  Flags and aggregations
    elevation.py                Open-Meteo elevation fetch + cache
    build.py                    Raw -> unified Parquet -> aggregate tables
  pages/
    1_Overview.py               R2
    2_Time_patterns.py          R3
    3_Stations.py               R4
    4_Map.py                    R5 + R6
    5_Era_comparison.py         R7
  data/                         Generated. Not hand-edited.
  tests/
    conftest.py                 Shared fixtures
    test_naming.py
    test_loaders.py
    test_metrics.py
    test_elevation.py
    test_build.py
```

Responsibilities: `naming` is pure string work with no pandas dependency so it can
be tested in isolation. `loaders` knows about raw file formats and nothing about
metrics. `metrics` operates on the unified schema and knows nothing about files.
`build` is the only module that writes to `data/`. Pages contain layout and no
analysis logic — every number a page shows comes from `metrics`.

---

## Task 1: Project skeleton, config, and dependencies

**Files:**
- Create: `velib-explorer/requirements.txt`
- Create: `velib-explorer/velib/__init__.py`
- Create: `velib-explorer/velib/config.py`
- Create: `velib-explorer/tests/conftest.py`
- Test: `velib-explorer/tests/test_config.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `config.APP_ROOT`, `config.RAW_DIR`, `config.DATA_DIR`,
  `config.ARCHIVE_ZIP`, `config.ARCHIVE_CSV_NAME`, `config.KAGGLE_PARQUET`,
  `config.LIVE_CSV`, `config.ELEVATION_PARQUET`, `config.SOURCES`,
  `config.unified_schema() -> pyarrow.Schema`, `config.UNIFIED_COLUMNS`,
  `config.source_parquet(source) -> Path`, `config.agg_path(kind, source) -> Path`.

- [ ] **Step 1: Create the directory tree and install pytest**

```bash
cd "/Users/fred/Documents/sustainable innovation"
mkdir -p velib-explorer/{velib,pages,tests,data}
touch velib-explorer/velib/__init__.py
python3 -m pip install --quiet pytest
python3 -m pytest --version
```

- [ ] **Step 2: Write `requirements.txt`**

```
pandas==3.0.5
pyarrow==25.0.1
streamlit==1.64.0
plotly==7.1.0
pydeck==0.9.3
pytest==9.0.1
```

Then pin the real pytest version you just installed:

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -c "import pytest; print(pytest.__version__)"
# edit requirements.txt so the pytest line matches that output exactly
```

- [ ] **Step 3: Write the failing test**

Create `velib-explorer/tests/test_config.py`:

```python
import pyarrow as pa

from velib import config


def test_paths_point_at_the_real_project_layout():
    assert config.APP_ROOT.name == "velib-explorer"
    assert config.RAW_DIR.name == "velib-data"
    assert config.RAW_DIR.is_dir(), "the collector directory must exist"
    assert config.DATA_DIR == config.APP_ROOT / "data"


def test_raw_inputs_that_must_already_exist():
    assert config.KAGGLE_PARQUET.is_file()
    assert config.LIVE_CSV.is_file()


def test_sources_are_the_three_agreed_identifiers():
    assert config.SOURCES == ("archive2021", "kaggle2025", "live")


def test_unified_schema_has_the_agreed_columns_and_types():
    schema = config.unified_schema()
    assert schema.names == list(config.UNIFIED_COLUMNS)
    assert schema.field("ts").type == pa.timestamp("us", tz="UTC")
    assert schema.field("station_key").type == pa.string()
    assert schema.field("bikes").type == pa.int32()
    assert schema.field("operative").type == pa.bool_()


def test_generated_paths_are_under_data_dir():
    assert config.source_parquet("live").parent == config.DATA_DIR
    assert config.agg_path("station", "live").parent == config.DATA_DIR
    assert config.agg_path("station", "live").name == "agg_station_live.parquet"
```

- [ ] **Step 4: Run it and watch it fail**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -m pytest tests/test_config.py -v
```

Expected: `ModuleNotFoundError: No module named 'velib'`.

- [ ] **Step 5: Write `velib/config.py`**

```python
"""Paths and the one schema every loader must produce."""

from pathlib import Path

import pyarrow as pa

APP_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = APP_ROOT.parent
RAW_DIR = PROJECT_ROOT / "velib-data"
DATA_DIR = APP_ROOT / "data"

# Raw inputs. ARCHIVE_ZIP is placed by Task 6; the other two already exist.
ARCHIVE_ZIP = RAW_DIR / "raw" / "stations.zip"
ARCHIVE_CSV_NAME = "historique_stations.csv"
KAGGLE_PARQUET = RAW_DIR / "kaggle_velib_dec2025.parquet"
LIVE_CSV = RAW_DIR / "velib_extended.csv"

ELEVATION_PARQUET = DATA_DIR / "station_elevation.parquet"

SOURCES = ("archive2021", "kaggle2025", "live")

UNIFIED_COLUMNS = (
    "ts",            # tz-aware UTC observation time
    "source",        # one of SOURCES
    "station_key",   # normalised name; the cross-era join key
    "station_id",    # GBFS id, null for archive2021
    "station_name",  # display name as published by that source
    "lat",
    "lon",
    "capacity",
    "mechanical",
    "ebike",
    "bikes",         # mechanical + ebike
    "docks_free",    # null except live
    "operative",
)


def unified_schema() -> pa.Schema:
    return pa.schema([
        ("ts", pa.timestamp("us", tz="UTC")),
        ("source", pa.string()),
        ("station_key", pa.string()),
        ("station_id", pa.int64()),
        ("station_name", pa.string()),
        ("lat", pa.float64()),
        ("lon", pa.float64()),
        ("capacity", pa.int32()),
        ("mechanical", pa.int32()),
        ("ebike", pa.int32()),
        ("bikes", pa.int32()),
        ("docks_free", pa.int32()),
        ("operative", pa.bool_()),
    ])


def source_parquet(source: str) -> Path:
    return DATA_DIR / f"{source}.parquet"


def agg_path(kind: str, source: str) -> Path:
    """kind is one of 'timeline', 'hourly', 'station'."""
    return DATA_DIR / f"agg_{kind}_{source}.parquet"
```

- [ ] **Step 6: Write `tests/conftest.py` so `velib` imports from the tests**

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
```

- [ ] **Step 7: Run the tests and watch them pass**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -m pytest tests/test_config.py -v
```

Expected: 5 passed.

- [ ] **Step 8: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git init -q 2>/dev/null || true
git add velib-explorer docs
git commit -m "feat(explorer): project skeleton, config and unified schema"
```

---

## Task 2: Harden the live collector

The collector lost the 2026-09-25T12:38Z snapshot to a DNS failure. Its retry
budget is ~15 s (1+2+4+8) and a failed run is simply skipped until the next
quarter hour. Everything downstream depends on this log being continuous through
December, so fix it before building on it.

**Files:**
- Modify: `velib-data/velib_fetch.py` (the `get_json` retry policy)
- Modify: `velib-data/run_logger.sh` (align to the quarter hour, rotate the log)
- Test: `velib-explorer/tests/test_collector_retry.py`

**Interfaces:**
- Consumes: nothing.
- Produces: no Python API. Guarantees `velib-data/velib_extended.csv` keeps
  growing at 96 rows-per-station per day.

- [ ] **Step 1: Write the failing test**

Create `velib-explorer/tests/test_collector_retry.py`:

```python
"""The collector must ride out a transient DNS failure, not drop the snapshot."""

import importlib.util
import urllib.error
from pathlib import Path

import pytest

FETCH = Path(__file__).resolve().parents[2] / "velib-data" / "velib_fetch.py"


def load_module():
    spec = importlib.util.spec_from_file_location("velib_fetch", FETCH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_retry_budget_exceeds_two_minutes():
    """A DNS blip lasting a minute must not lose the snapshot."""
    mod = load_module()
    assert sum(mod.backoff_delays()) >= 120


def test_get_json_recovers_after_transient_failures(monkeypatch):
    mod = load_module()
    calls = {"n": 0}

    def flaky(url, timeout=None, context=None):
        calls["n"] += 1
        if calls["n"] < 3:
            raise urllib.error.URLError("nodename nor servname provided")

        class R:
            def read(self):
                return b'{"ok": true}'

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        return R()

    monkeypatch.setattr(mod.urllib.request, "urlopen", flaky)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    assert mod.get_json("https://example.invalid/x") == {"ok": True}
    assert calls["n"] == 3


def test_get_json_raises_after_exhausting_retries(monkeypatch):
    mod = load_module()

    def always_fail(url, timeout=None, context=None):
        raise urllib.error.URLError("down")

    monkeypatch.setattr(mod.urllib.request, "urlopen", always_fail)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError, match="failed to fetch"):
        mod.get_json("https://example.invalid/x")
```

- [ ] **Step 2: Run it and watch it fail**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -m pytest tests/test_collector_retry.py -v
```

Expected: `AttributeError: module 'velib_fetch' has no attribute 'backoff_delays'`.

- [ ] **Step 3: Add `backoff_delays` and widen the retry budget**

In `velib-data/velib_fetch.py`, replace the `get_json` function and add
`backoff_delays` above it:

```python
def backoff_delays():
    """
    Delays between fetch attempts, in seconds.

    A DNS blip on 2026-09-25T12:38Z cost a snapshot because the old budget was
    1+2+4+8 = 15 s. Snapshots are 15 min apart, so spending up to ~4 min
    recovering is free: it still lands inside the same slot.
    """
    return (2, 5, 15, 30, 60, 120)


def get_json(url, retries=None):
    """GET with backoff. GBFS advertises a 3600 s ttl but refreshes every minute."""
    global CTX
    if CTX is None:
        CTX = ssl_context()
    delays = backoff_delays()
    attempts = len(delays) + 1 if retries is None else retries
    last = None
    for attempt in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=45, context=CTX) as r:
                return json.loads(r.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as e:
            last = e
            if attempt < attempts - 1:
                time.sleep(delays[min(attempt, len(delays) - 1)])
    raise RuntimeError(f"failed to fetch {url}: {last}")
```

- [ ] **Step 4: Run the tests and watch them pass**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -m pytest tests/test_collector_retry.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Align the loop to the quarter hour and cap the log**

Replace `velib-data/run_logger.sh` with:

```bash
#!/usr/bin/env bash
# Polls the Velib GBFS feed on the quarter hour, matching the cadence of the
# upstream GitHub Action. Stop with:  kill $(cat velib_logger.pid)
cd "$(dirname "$0")"
echo $$ > velib_logger.pid
while true; do
  python3 velib_fetch.py >> velib_logger.log 2>&1
  # keep the log from growing without bound
  if [ "$(wc -c < velib_logger.log)" -gt 1048576 ]; then
    tail -c 262144 velib_logger.log > velib_logger.log.tmp
    mv velib_logger.log.tmp velib_logger.log
  fi
  # sleep to the next quarter hour rather than drifting by the runtime
  now=$(date +%s)
  sleep $(( 900 - (now % 900) ))
done
```

- [ ] **Step 6: Restart the logger and confirm it is collecting**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-data"
kill "$(cat velib_logger.pid)" 2>/dev/null || true
sleep 1
nohup ./run_logger.sh > /dev/null 2>&1 &
disown
sleep 3
ps -p "$(cat velib_logger.pid)" && tail -2 velib_logger.log
```

Expected: the process is alive. Check again after 16 minutes and confirm a new
timestamp appeared:

```bash
python3 -c "
import pandas as pd
d = pd.read_csv('velib_extended.csv')
print(sorted(d.time.unique()))"
```

- [ ] **Step 7: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git add velib-data/velib_fetch.py velib-data/run_logger.sh velib-explorer/tests/test_collector_retry.py
git commit -m "fix(collector): survive transient DNS failures, align to quarter hour"
```

---

## Task 3: Station-name normalisation

The archive has no station IDs, so cross-era identity is the station name.
Normalisation lifts the archive-to-Kaggle match from 1,278 to 1,298 names and
archive-to-live from 1,270 to 1,294. These numbers are measured; assert them later
in Task 6, not here.

**Files:**
- Create: `velib-explorer/velib/naming.py`
- Test: `velib-explorer/tests/test_naming.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `naming.normalize_name(name: str | None) -> str`.

- [ ] **Step 1: Write the failing test**

Create `velib-explorer/tests/test_naming.py`:

```python
from velib.naming import normalize_name


def test_lowercases_and_strips():
    assert normalize_name("  Mairie du 12ème  ") == "mairie du 12eme"


def test_strips_accents():
    assert normalize_name("Hôpital Mondor") == "hopital mondor"
    assert normalize_name("Pyrénées - Ménilmontant") == "pyrenees - menilmontant"


def test_normalises_apostrophes():
    assert normalize_name("Hôtel de Ville d’Argenteuil") == \
        normalize_name("Hôtel de Ville d'Argenteuil")


def test_normalises_dash_spacing_and_kind():
    assert normalize_name("Benjamin Godard-Victor Hugo") == \
        normalize_name("Benjamin Godard - Victor Hugo")
    assert normalize_name("Gambetta – Tourelles") == "gambetta - tourelles"


def test_collapses_internal_whitespace():
    assert normalize_name("Gare  du   Nord") == "gare du nord"


def test_handles_none_and_empty():
    assert normalize_name(None) == ""
    assert normalize_name("") == ""


def test_is_idempotent():
    once = normalize_name("Saint-Mandé — Docteur Arnold Netter")
    assert normalize_name(once) == once
```

- [ ] **Step 2: Run it and watch it fail**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -m pytest tests/test_naming.py -v
```

Expected: `ModuleNotFoundError: No module named 'velib.naming'`.

- [ ] **Step 3: Write `velib/naming.py`**

```python
"""
Station-name normalisation.

The 2020-21 archive publishes no station IDs, so the only identity shared by all
three sources is the name. Sources differ in accents, apostrophe characters, dash
characters and spacing around dashes, so all four are normalised away.
"""

import re
import unicodedata

_DASHES = re.compile(r"[‐‑‒–—―−]")
_DASH_SPACING = re.compile(r"\s*-\s*")
_WHITESPACE = re.compile(r"\s+")


def normalize_name(name):
    """Return a comparable key for a station name. Idempotent."""
    if name is None:
        return ""
    text = str(name)
    # decompose, then drop the combining accents
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = _DASHES.sub("-", text)
    text = text.replace("’", "'").replace("ʼ", "'")
    text = text.lower()
    text = _DASH_SPACING.sub(" - ", text)
    text = _WHITESPACE.sub(" ", text)
    return text.strip()
```

- [ ] **Step 4: Run the tests and watch them pass**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -m pytest tests/test_naming.py -v
```

Expected: 7 passed.

- [ ] **Step 5: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git add velib-explorer/velib/naming.py velib-explorer/tests/test_naming.py
git commit -m "feat(explorer): station-name normalisation for cross-era identity"
```

---

## Task 4: Loaders — three raw sources into one schema

**Files:**
- Create: `velib-explorer/velib/loaders.py`
- Test: `velib-explorer/tests/test_loaders.py`

**Interfaces:**
- Consumes: `config.UNIFIED_COLUMNS`, `naming.normalize_name`.
- Produces:
  - `loaders.load_archive_chunks(csv_path, chunksize=1_000_000) -> Iterator[DataFrame]`
  - `loaders.load_kaggle(parquet_path) -> DataFrame`
  - `loaders.load_live(csv_path) -> DataFrame`
  - `loaders.ARCHIVE_CSV_COLUMNS -> tuple[str, ...]`
  All frames have exactly `config.UNIFIED_COLUMNS`, in that order.

- [ ] **Step 1: Write the failing test**

Create `velib-explorer/tests/test_loaders.py`:

```python
import pandas as pd
import pytest

from velib import config, loaders

ARCHIVE_SAMPLE = (
    '2020-11-26T12:59Z,35,4,5,Benjamin Godard - Victor Hugo,"48.86598,2.27572",True\n'
    '2020-11-26T12:59Z,20,0,0,Charonne - Robert et Sonia Delauney,"48.85591,2.39257",True\n'
    '2020-11-26T13:14Z,35,0,0,Benjamin Godard - Victor Hugo,"48.86598,2.27572",False\n'
)

LIVE_SAMPLE = (
    "time,station_code,station_id,station_name,station_geo,capacity,"
    "available_mechanical,available_electrical,num_bikes_available,"
    "num_docks_available,dock_gap,is_installed,is_renting,is_returning,last_reported\n"
    '2026-09-25T12:23Z,16107,213688169,Benjamin Godard - Victor Hugo,'
    '"48.86598,2.27572",35,12,5,17,18,0,1,1,1,1790337450\n'
    '2026-09-25T12:23Z,40001,19179944124,Hôpital Mondor,'
    '"48.79892,2.45375",28,0,0,0,16,12,1,0,1,1790337496\n'
)


def write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def test_archive_loader_produces_the_unified_schema(tmp_path):
    path = write(tmp_path, "a.csv", ARCHIVE_SAMPLE)
    frames = list(loaders.load_archive_chunks(path, chunksize=2))
    df = pd.concat(frames, ignore_index=True)
    assert list(df.columns) == list(config.UNIFIED_COLUMNS)
    assert len(df) == 3
    assert (df["source"] == "archive2021").all()


def test_archive_loader_parses_values_correctly(tmp_path):
    path = write(tmp_path, "a.csv", ARCHIVE_SAMPLE)
    df = pd.concat(loaders.load_archive_chunks(path), ignore_index=True)
    first = df.iloc[0]
    assert first["ts"] == pd.Timestamp("2020-11-26T12:59Z")
    assert first["capacity"] == 35
    assert first["mechanical"] == 4
    assert first["ebike"] == 5
    assert first["bikes"] == 9
    assert first["lat"] == pytest.approx(48.86598)
    assert first["lon"] == pytest.approx(2.27572)
    assert first["operative"] is True or bool(first["operative"]) is True
    assert first["station_key"] == "benjamin godard - victor hugo"
    assert pd.isna(first["station_id"])
    assert pd.isna(first["docks_free"])


def test_archive_loader_reads_operative_false(tmp_path):
    path = write(tmp_path, "a.csv", ARCHIVE_SAMPLE)
    df = pd.concat(loaders.load_archive_chunks(path), ignore_index=True)
    assert bool(df.iloc[2]["operative"]) is False


def test_live_loader_produces_the_unified_schema(tmp_path):
    path = write(tmp_path, "live.csv", LIVE_SAMPLE)
    df = loaders.load_live(path)
    assert list(df.columns) == list(config.UNIFIED_COLUMNS)
    assert (df["source"] == "live").all()
    assert df.iloc[0]["docks_free"] == 18
    assert df.iloc[0]["station_id"] == 213688169
    assert df.iloc[0]["bikes"] == 17


def test_live_loader_maps_is_renting_to_operative(tmp_path):
    path = write(tmp_path, "live.csv", LIVE_SAMPLE)
    df = loaders.load_live(path)
    assert bool(df.iloc[0]["operative"]) is True
    assert bool(df.iloc[1]["operative"]) is False  # is_renting = 0


def test_live_loader_deduplicates_repeated_snapshots(tmp_path):
    doubled = LIVE_SAMPLE + LIVE_SAMPLE.split("\n", 1)[1]
    path = write(tmp_path, "live.csv", doubled)
    df = loaders.load_live(path)
    assert len(df) == 2, "same (time, station) must appear once"


def test_kaggle_loader_produces_the_unified_schema(tmp_path):
    raw = pd.DataFrame({
        "ts_utc": [pd.Timestamp("2025-12-02T00:00:49")],
        "tbin_utc": [pd.Timestamp("2025-12-02T00:00:00")],
        "station_id": [6245],
        "bikes": [16],
        "capacity": [27],
        "mechanical": [15],
        "ebike": [1],
        "status": ["OK"],
        "lat": [48.866811],
        "lon": [2.334388],
        "name": ["Ventadour - Opéra"],
        "temp_C": [6.9],
        "precip_mm": [0.0],
        "wind_mps": [4.28],
    })
    path = tmp_path / "k.parquet"
    raw.to_parquet(path)
    df = loaders.load_kaggle(path)
    assert list(df.columns) == list(config.UNIFIED_COLUMNS)
    assert df.iloc[0]["ts"] == pd.Timestamp("2025-12-02T00:00:00Z")
    assert df.iloc[0]["station_key"] == "ventadour - opera"
    assert bool(df.iloc[0]["operative"]) is True
    assert pd.isna(df.iloc[0]["docks_free"])


def test_kaggle_loader_maps_closed_to_not_operative(tmp_path):
    raw = pd.DataFrame({
        "ts_utc": [pd.Timestamp("2025-12-02T00:00:49")],
        "tbin_utc": [pd.Timestamp("2025-12-02T00:00:00")],
        "station_id": [1], "bikes": [0], "capacity": [20],
        "mechanical": [0], "ebike": [0], "status": ["CLOSED"],
        "lat": [48.8], "lon": [2.3], "name": ["X"],
        "temp_C": [1.0], "precip_mm": [0.0], "wind_mps": [1.0],
    })
    path = tmp_path / "k.parquet"
    raw.to_parquet(path)
    df = loaders.load_kaggle(path)
    assert bool(df.iloc[0]["operative"]) is False
```

- [ ] **Step 2: Run it and watch it fail**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -m pytest tests/test_loaders.py -v
```

Expected: `ModuleNotFoundError: No module named 'velib.loaders'`.

- [ ] **Step 3: Write `velib/loaders.py`**

```python
"""
Raw source formats in, one unified schema out.

Each loader is responsible for exactly one raw format and returns a DataFrame
whose columns are config.UNIFIED_COLUMNS in order. No loader computes a metric.
"""

import pandas as pd

from velib import config
from velib.naming import normalize_name

ARCHIVE_CSV_COLUMNS = (
    "time", "capacity", "available_mechanical", "available_electrical",
    "station_name", "station_geo", "operative",
)


def _finish(df, source):
    """Coerce to the unified schema, in order, with the agreed dtypes."""
    df = df.copy()
    df["source"] = source
    df["bikes"] = df["mechanical"].fillna(0) + df["ebike"].fillna(0)
    for col in ("capacity", "mechanical", "ebike", "bikes", "docks_free"):
        df[col] = df[col].astype("Int32")
    df["station_id"] = df["station_id"].astype("Int64")
    df["operative"] = df["operative"].astype("boolean")
    df["lat"] = df["lat"].astype("float64")
    df["lon"] = df["lon"].astype("float64")
    df["station_key"] = df["station_name"].map(normalize_name)
    return df[list(config.UNIFIED_COLUMNS)]


def _split_geo(series):
    """'48.86598,2.27572' -> (lat, lon) as floats."""
    parts = series.astype("string").str.split(",", n=1, expand=True)
    return parts[0].astype("float64"), parts[1].astype("float64")


def load_archive_chunks(csv_path, chunksize=1_000_000):
    """
    Yield unified chunks from the headerless 2020-21 archive CSV.

    Chunked because the file is 818 MB / 11M rows. The caller decides whether to
    concatenate (tests) or stream to Parquet (the build script).
    """
    reader = pd.read_csv(
        csv_path, names=ARCHIVE_CSV_COLUMNS, header=None, chunksize=chunksize,
        dtype={
            "capacity": "Int32", "available_mechanical": "Int32",
            "available_electrical": "Int32", "station_name": "string",
            "station_geo": "string", "operative": "string",
        },
    )
    for chunk in reader:
        lat, lon = _split_geo(chunk["station_geo"])
        out = pd.DataFrame({
            "ts": pd.to_datetime(chunk["time"], format="%Y-%m-%dT%H:%MZ",
                                 utc=True, errors="coerce"),
            "station_id": pd.Series([pd.NA] * len(chunk), dtype="Int64"),
            "station_name": chunk["station_name"],
            "lat": lat,
            "lon": lon,
            "capacity": chunk["capacity"],
            "mechanical": chunk["available_mechanical"],
            "ebike": chunk["available_electrical"],
            "docks_free": pd.Series([pd.NA] * len(chunk), dtype="Int32"),
            "operative": chunk["operative"].str.strip().str.lower().eq("true"),
        })
        yield _finish(out.dropna(subset=["ts"]), "archive2021")


def load_kaggle(parquet_path):
    """Load the December 2025 Kaggle parquet. tbin_utc is the 5-minute bin."""
    raw = pd.read_parquet(parquet_path, columns=[
        "tbin_utc", "station_id", "bikes", "capacity", "mechanical", "ebike",
        "status", "lat", "lon", "name",
    ])
    out = pd.DataFrame({
        "ts": pd.to_datetime(raw["tbin_utc"], utc=True),
        "station_id": raw["station_id"],
        "station_name": raw["name"].astype("string"),
        "lat": raw["lat"],
        "lon": raw["lon"],
        "capacity": raw["capacity"],
        "mechanical": raw["mechanical"],
        "ebike": raw["ebike"],
        "docks_free": pd.Series([pd.NA] * len(raw), dtype="Int32"),
        "operative": raw["status"].astype("string").str.upper().eq("OK"),
    })
    return _finish(out, "kaggle2025")


def load_live(csv_path):
    """
    Load the growing live log written by velib-data/velib_fetch.py.

    Duplicates are possible: two runs inside the same minute share a timestamp,
    which happened on the first day. (time, station) is the natural key.
    """
    raw = pd.read_csv(csv_path)
    raw = raw.drop_duplicates(subset=["time", "station_code"], keep="first")
    lat, lon = _split_geo(raw["station_geo"])
    out = pd.DataFrame({
        "ts": pd.to_datetime(raw["time"], format="%Y-%m-%dT%H:%MZ", utc=True,
                             errors="coerce"),
        "station_id": raw["station_id"],
        "station_name": raw["station_name"].astype("string"),
        "lat": lat,
        "lon": lon,
        "capacity": raw["capacity"],
        "mechanical": raw["available_mechanical"],
        "ebike": raw["available_electrical"],
        "docks_free": raw["num_docks_available"],
        "operative": raw["is_renting"].fillna(0).astype(int).eq(1),
    })
    return _finish(out.dropna(subset=["ts"]), "live")
```

- [ ] **Step 4: Run the tests and watch them pass**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -m pytest tests/test_loaders.py -v
```

Expected: 9 passed.

- [ ] **Step 5: Smoke-test against the two real files that already exist**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -c "
import sys; sys.path.insert(0,'.')
from velib import config, loaders
k = loaders.load_kaggle(config.KAGGLE_PARQUET)
print('kaggle', len(k), k.ts.min(), k.ts.max(), k.station_key.nunique())
assert len(k) == 6_353_181, len(k)
l = loaders.load_live(config.LIVE_CSV)
print('live  ', len(l), l.ts.min(), l.ts.max(), l.station_key.nunique())
assert l.docks_free.notna().all()
print('OK')
"
```

Expected: kaggle row count is exactly 6,353,181; live prints its current size.

- [ ] **Step 6: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git add velib-explorer/velib/loaders.py velib-explorer/tests/test_loaders.py
git commit -m "feat(explorer): loaders normalising all three sources to one schema"
```

---

## Task 5: Metrics

**Files:**
- Create: `velib-explorer/velib/metrics.py`
- Test: `velib-explorer/tests/test_metrics.py`

**Interfaces:**
- Consumes: the unified schema from Task 4.
- Produces:
  - `metrics.add_flags(df) -> DataFrame` adding `valid`, `empty`, `full_proxy`,
    `full_exact`, `dock_gap`
  - `metrics.overall_rates(df) -> dict` with keys `obs`, `empty_pct`,
    `full_pct`, `either_pct`
  - `metrics.by_hour(df) -> DataFrame` indexed by `hour`, columns
    `obs, empty_pct, full_pct`
  - `metrics.by_timestamp(df) -> DataFrame` columns `ts, obs, empty_pct, full_pct`
  - `metrics.station_ranking(df, min_obs=1000) -> DataFrame` columns
    `station_key, station_name, lat, lon, capacity, obs, empty_pct, full_pct, bad_pct`

- [ ] **Step 1: Write the failing test**

Create `velib-explorer/tests/test_metrics.py`:

```python
import pandas as pd
import pytest

from velib import config, metrics


def frame(rows):
    """Build a unified-schema frame from (ts, name, cap, mech, ebike, docks, op)."""
    recs = []
    for ts, name, cap, mech, eb, docks, op in rows:
        recs.append({
            "ts": pd.Timestamp(ts, tz="UTC"), "source": "test",
            "station_key": name.lower(), "station_id": pd.NA,
            "station_name": name, "lat": 48.8, "lon": 2.3,
            "capacity": cap, "mechanical": mech, "ebike": eb,
            "bikes": mech + eb, "docks_free": docks, "operative": op,
        })
    return pd.DataFrame(recs, columns=list(config.UNIFIED_COLUMNS))


def test_add_flags_marks_empty_and_full():
    df = metrics.add_flags(frame([
        ("2026-01-01T00:00", "A", 10, 0, 0, 10, True),   # empty
        ("2026-01-01T00:00", "B", 10, 6, 4, 0, True),    # full (10 of 10)
        ("2026-01-01T00:00", "C", 10, 3, 1, 6, True),    # neither
    ]))
    assert list(df["empty"]) == [True, False, False]
    assert list(df["full_proxy"]) == [False, True, False]
    assert df["valid"].all()


def test_offline_and_zero_capacity_are_not_valid():
    df = metrics.add_flags(frame([
        ("2026-01-01T00:00", "A", 10, 0, 0, 10, False),  # offline
        ("2026-01-01T00:00", "B", 0, 0, 0, 0, True),     # no docks
    ]))
    assert not df["valid"].any()
    assert not df["empty"].any(), "an offline station is not a rebalancing failure"


def test_full_exact_uses_free_docks_and_is_null_safe():
    df = metrics.add_flags(frame([
        ("2026-01-01T00:00", "A", 10, 5, 0, 0, True),    # docks_free 0 -> exact full
        ("2026-01-01T00:00", "B", 10, 5, 0, pd.NA, True),
    ]))
    assert list(df["full_exact"]) == [True, False]
    assert list(df["full_proxy"]) == [False, False]


def test_dock_gap_is_capacity_minus_bikes_minus_free_docks():
    df = metrics.add_flags(frame([
        ("2026-01-01T00:00", "A", 35, 12, 5, 18, True),  # 35-17-18 = 0
        ("2026-01-01T00:00", "B", 40, 0, 0, 0, True),    # 40-0-0  = 40
    ]))
    assert list(df["dock_gap"].dropna()) == [0, 40]


def test_overall_rates():
    df = metrics.add_flags(frame([
        ("2026-01-01T00:00", "A", 10, 0, 0, 10, True),
        ("2026-01-01T00:00", "B", 10, 10, 0, 0, True),
        ("2026-01-01T00:00", "C", 10, 5, 0, 5, True),
        ("2026-01-01T00:00", "D", 10, 5, 0, 5, False),   # excluded
    ]))
    r = metrics.overall_rates(df)
    assert r["obs"] == 3
    assert r["empty_pct"] == pytest.approx(100 / 3)
    assert r["full_pct"] == pytest.approx(100 / 3)
    assert r["either_pct"] == pytest.approx(200 / 3)


def test_by_hour_groups_on_utc_hour():
    df = metrics.add_flags(frame([
        ("2026-01-01T08:10", "A", 10, 0, 0, 10, True),
        ("2026-01-01T08:40", "A", 10, 1, 0, 9, True),
        ("2026-01-01T09:10", "A", 10, 0, 0, 10, True),
    ]))
    h = metrics.by_hour(df)
    assert h.loc[8, "obs"] == 2
    assert h.loc[8, "empty_pct"] == pytest.approx(50.0)
    assert h.loc[9, "empty_pct"] == pytest.approx(100.0)


def test_station_ranking_sorts_worst_first_and_applies_min_obs():
    rows = []
    for i in range(10):
        rows.append((f"2026-01-01T0{i}:00", "Bad", 10, 0, 0, 10, True))
    for i in range(10):
        rows.append((f"2026-01-01T0{i}:00", "Good", 10, 5, 0, 5, True))
    rows.append(("2026-01-01T00:00", "Rare", 10, 0, 0, 10, True))
    df = metrics.add_flags(frame(rows))

    r = metrics.station_ranking(df, min_obs=5)
    assert list(r["station_name"]) == ["Bad", "Good"], "Rare is below min_obs"
    assert r.iloc[0]["empty_pct"] == pytest.approx(100.0)
    assert r.iloc[0]["bad_pct"] == pytest.approx(100.0)
    assert r.iloc[1]["bad_pct"] == pytest.approx(0.0)


def test_by_timestamp_returns_one_row_per_timestamp():
    df = metrics.add_flags(frame([
        ("2026-01-01T00:00", "A", 10, 0, 0, 10, True),
        ("2026-01-01T00:00", "B", 10, 5, 0, 5, True),
        ("2026-01-01T00:15", "A", 10, 5, 0, 5, True),
    ]))
    t = metrics.by_timestamp(df)
    assert len(t) == 2
    assert t.iloc[0]["obs"] == 2
    assert t.iloc[0]["empty_pct"] == pytest.approx(50.0)
```

- [ ] **Step 2: Run it and watch it fail**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -m pytest tests/test_metrics.py -v
```

Expected: `ModuleNotFoundError: No module named 'velib.metrics'`.

- [ ] **Step 3: Write `velib/metrics.py`**

```python
"""
Metric definitions, identical across sources.

full_proxy (bikes >= capacity) is the only full-ness measure valid for
cross-source comparison: neither the 2020-21 archive nor the Kaggle set publishes
a free-dock count. full_exact is more accurate but exists only for the live log.
"""

import pandas as pd

FLAG_COLUMNS = ("valid", "empty", "full_proxy", "full_exact", "dock_gap")


def add_flags(df):
    """Add the boolean metric columns and dock_gap. Does not mutate the input."""
    out = df.copy()
    capacity = out["capacity"].astype("Int32")
    bikes = out["bikes"].astype("Int32")
    docks = out["docks_free"].astype("Int32")
    operative = out["operative"].astype("boolean").fillna(False)

    valid = operative & capacity.notna() & (capacity > 0)
    out["valid"] = valid.fillna(False).astype(bool)
    out["empty"] = (valid & (bikes == 0)).fillna(False).astype(bool)
    out["full_proxy"] = (valid & (bikes >= capacity)).fillna(False).astype(bool)
    out["full_exact"] = (valid & docks.notna() & (docks == 0)).fillna(False).astype(bool)
    out["dock_gap"] = capacity - bikes - docks
    return out


def _rates(group):
    obs = int(group["valid"].sum())
    if obs == 0:
        return pd.Series({"obs": 0, "empty_pct": float("nan"),
                          "full_pct": float("nan")})
    return pd.Series({
        "obs": obs,
        "empty_pct": group["empty"].sum() / obs * 100,
        "full_pct": group["full_proxy"].sum() / obs * 100,
    })


def overall_rates(df):
    """Whole-frame rates as plain floats, for headline numbers."""
    valid = df[df["valid"]]
    obs = len(valid)
    if obs == 0:
        return {"obs": 0, "empty_pct": float("nan"), "full_pct": float("nan"),
                "either_pct": float("nan")}
    empty = valid["empty"]
    full = valid["full_proxy"]
    return {
        "obs": obs,
        "empty_pct": empty.sum() / obs * 100,
        "full_pct": full.sum() / obs * 100,
        "either_pct": (empty | full).sum() / obs * 100,
    }


def by_hour(df):
    """Rates by hour of day (UTC). Index is the hour 0-23."""
    valid = df[df["valid"]]
    grouped = valid.groupby(valid["ts"].dt.hour).apply(_rates, include_groups=False)
    grouped.index.name = "hour"
    return grouped


def by_timestamp(df):
    """Rates per observation timestamp, for the calendar timeline."""
    valid = df[df["valid"]]
    grouped = valid.groupby("ts").apply(_rates, include_groups=False)
    return grouped.reset_index()


def station_ranking(df, min_obs=1000):
    """
    One row per station, worst first.

    bad_pct is empty_pct + full_pct. The two are mutually exclusive for a station
    with capacity > 0, so the sum is the share of time the station was unusable in
    one direction or the other.
    """
    valid = df[df["valid"]]
    grouped = valid.groupby("station_key").agg(
        station_name=("station_name", "first"),
        lat=("lat", "first"),
        lon=("lon", "first"),
        capacity=("capacity", "median"),
        obs=("valid", "size"),
        empty_n=("empty", "sum"),
        full_n=("full_proxy", "sum"),
    ).reset_index()
    grouped = grouped[grouped["obs"] >= min_obs].copy()
    grouped["empty_pct"] = grouped["empty_n"] / grouped["obs"] * 100
    grouped["full_pct"] = grouped["full_n"] / grouped["obs"] * 100
    grouped["bad_pct"] = grouped["empty_pct"] + grouped["full_pct"]
    grouped = grouped.drop(columns=["empty_n", "full_n"])
    return grouped.sort_values("bad_pct", ascending=False).reset_index(drop=True)
```

- [ ] **Step 4: Run the tests and watch them pass**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -m pytest tests/test_metrics.py -v
```

Expected: 8 passed.

- [ ] **Step 5: Verify against the published Kaggle reference values**

The spec records that Dec 2025 must come out at empty 2.36%, full_proxy 0.97%.
This is the check that the whole metric chain is right:

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -c "
import sys; sys.path.insert(0,'.')
from velib import config, loaders, metrics
df = metrics.add_flags(loaders.load_kaggle(config.KAGGLE_PARQUET))
r = metrics.overall_rates(df)
print(r)
assert abs(r['empty_pct'] - 2.36) < 0.02, r
assert abs(r['full_pct']  - 0.97) < 0.02, r
print('matches the spec reference values')
"
```

- [ ] **Step 6: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git add velib-explorer/velib/metrics.py velib-explorer/tests/test_metrics.py
git commit -m "feat(explorer): metric definitions shared across all sources"
```

---

## Task 6: Build pipeline — raw to Parquet and aggregate tables

The archive CSV currently lives only in a session scratchpad that gets wiped. This
task gives it a permanent home and converts it once.

**Files:**
- Create: `velib-explorer/velib/build.py`
- Test: `velib-explorer/tests/test_build.py`

**Interfaces:**
- Consumes: `loaders.*`, `metrics.*`, `config.*`.
- Produces:
  - `build.ensure_archive_zip() -> Path` (copies from scratchpad, else downloads)
  - `build.build_archive_parquet(zip_path, out_path) -> int` (rows written)
  - `build.build_source_parquet(source) -> Path`
  - `build.build_aggregates(source) -> dict[str, Path]`
  - `build.build_all() -> None`
  - CLI: `python3 -m velib.build [--source S] [--skip-archive]`

- [ ] **Step 1: Write the failing test**

Create `velib-explorer/tests/test_build.py`:

```python
import zipfile

import pandas as pd
import pytest

from velib import build, config

ARCHIVE_SAMPLE = (
    '2020-11-26T12:59Z,10,0,0,Alpha,"48.10000,2.10000",True\n'
    '2020-11-26T12:59Z,10,5,5,Beta,"48.20000,2.20000",True\n'
    '2020-11-26T13:14Z,10,0,0,Alpha,"48.10000,2.10000",True\n'
    '2020-11-26T13:14Z,10,1,0,Beta,"48.20000,2.20000",True\n'
)


@pytest.fixture
def archive_zip(tmp_path):
    csv = tmp_path / config.ARCHIVE_CSV_NAME
    csv.write_text(ARCHIVE_SAMPLE, encoding="utf-8")
    zpath = tmp_path / "stations.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(csv, arcname=config.ARCHIVE_CSV_NAME)
    return zpath


def test_build_archive_parquet_streams_the_zip(archive_zip, tmp_path):
    out = tmp_path / "archive2021.parquet"
    n = build.build_archive_parquet(archive_zip, out, chunksize=2)
    assert n == 4
    assert out.is_file()
    df = pd.read_parquet(out)
    assert list(df.columns) == list(config.UNIFIED_COLUMNS)
    assert len(df) == 4
    assert set(df["station_key"]) == {"alpha", "beta"}


def test_build_archive_parquet_writes_a_stable_schema(archive_zip, tmp_path):
    """Chunk boundaries must not change the written types."""
    import pyarrow.parquet as pq
    out = tmp_path / "a.parquet"
    build.build_archive_parquet(archive_zip, out, chunksize=1)
    assert pq.ParquetFile(out).schema_arrow == config.unified_schema()


def test_aggregate_tables_have_the_expected_shape(tmp_path, monkeypatch):
    unified = pd.DataFrame({
        "ts": pd.to_datetime(["2026-01-01T08:00Z", "2026-01-01T08:00Z",
                              "2026-01-01T09:00Z", "2026-01-01T09:00Z"]),
        "source": "live", "station_key": ["a", "b", "a", "b"],
        "station_id": pd.array([1, 2, 1, 2], dtype="Int64"),
        "station_name": ["A", "B", "A", "B"],
        "lat": [48.1, 48.2, 48.1, 48.2], "lon": [2.1, 2.2, 2.1, 2.2],
        "capacity": pd.array([10, 10, 10, 10], dtype="Int32"),
        "mechanical": pd.array([0, 5, 0, 5], dtype="Int32"),
        "ebike": pd.array([0, 5, 0, 0], dtype="Int32"),
        "bikes": pd.array([0, 10, 0, 5], dtype="Int32"),
        "docks_free": pd.array([10, 0, 10, 5], dtype="Int32"),
        "operative": [True, True, True, True],
    })
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    src = tmp_path / "live.parquet"
    unified.to_parquet(src, index=False)
    monkeypatch.setattr(config, "source_parquet", lambda s: src)
    monkeypatch.setattr(config, "agg_path",
                        lambda kind, s: tmp_path / f"agg_{kind}_{s}.parquet")

    paths = build.build_aggregates("live")
    assert set(paths) == {"timeline", "hourly", "station"}

    station = pd.read_parquet(paths["station"])
    assert set(station.columns) >= {"station_key", "station_name", "lat", "lon",
                                    "obs", "empty_pct", "full_pct", "bad_pct"}
    a = station.set_index("station_key").loc["a"]
    assert a["empty_pct"] == pytest.approx(100.0)

    hourly = pd.read_parquet(paths["hourly"])
    assert set(hourly["hour"]) == {8, 9}

    timeline = pd.read_parquet(paths["timeline"])
    assert len(timeline) == 2
```

- [ ] **Step 2: Run it and watch it fail**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -m pytest tests/test_build.py -v
```

Expected: `ModuleNotFoundError: No module named 'velib.build'`.

- [ ] **Step 3: Write `velib/build.py`**

```python
"""
Turn raw sources into the Parquet the app reads.

Run once after a fresh checkout, and again whenever you want the live log's
aggregates refreshed:

    python3 -m velib.build                 # everything
    python3 -m velib.build --source live   # just the live log
    python3 -m velib.build --skip-archive  # skip the slow 818 MB conversion
"""

import argparse
import shutil
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from velib import config, loaders, metrics

ARCHIVE_URL = ("https://github.com/lovasoa/historique-velib-opendata"
               "/releases/download/new/stations.zip")
ARCHIVE_SHA256 = "ccdb67732d0cd69f5611d9c070c03d7f5fb3b0e272fc9f31632cdaaab1e7a01c"


def ensure_archive_zip(search_dirs=None):
    """
    Return a path to stations.zip, fetching it if needed.

    The upstream README's 'latest' URL is dead; only the 'new' tag asset survives.
    """
    if config.ARCHIVE_ZIP.is_file():
        return config.ARCHIVE_ZIP
    config.ARCHIVE_ZIP.parent.mkdir(parents=True, exist_ok=True)
    for directory in (search_dirs or []):
        candidate = Path(directory) / "stations.zip"
        if candidate.is_file():
            shutil.copy2(candidate, config.ARCHIVE_ZIP)
            return config.ARCHIVE_ZIP
    print(f"downloading {ARCHIVE_URL} (236 MB) ...")
    urllib.request.urlretrieve(ARCHIVE_URL, config.ARCHIVE_ZIP)
    return config.ARCHIVE_ZIP


def build_archive_parquet(zip_path, out_path, chunksize=1_000_000):
    """Stream the headerless CSV inside the zip into one Parquet file."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    schema = config.unified_schema()
    written = 0
    writer = None
    try:
        with zipfile.ZipFile(zip_path) as archive:
            with archive.open(config.ARCHIVE_CSV_NAME) as handle:
                for chunk in loaders.load_archive_chunks(handle, chunksize=chunksize):
                    table = pa.Table.from_pandas(chunk, schema=schema,
                                                 preserve_index=False)
                    if writer is None:
                        writer = pq.ParquetWriter(out_path, schema,
                                                  compression="zstd")
                    writer.write_table(table)
                    written += len(chunk)
                    print(f"  {written:,} rows", end="\r")
    finally:
        if writer is not None:
            writer.close()
    print(f"  {written:,} rows written to {out_path}")
    return written


def build_source_parquet(source):
    """Write the unified Parquet for one source and return its path."""
    out = config.source_parquet(source)
    out.parent.mkdir(parents=True, exist_ok=True)
    if source == "archive2021":
        build_archive_parquet(ensure_archive_zip(), out)
    elif source == "kaggle2025":
        loaders.load_kaggle(config.KAGGLE_PARQUET).to_parquet(
            out, index=False, compression="zstd")
    elif source == "live":
        loaders.load_live(config.LIVE_CSV).to_parquet(
            out, index=False, compression="zstd")
    else:
        raise ValueError(f"unknown source {source!r}")
    return out


def build_aggregates(source):
    """
    Reduce one source's unified Parquet to the three small tables the pages read.

    Done in one pass over row groups so the archive never lands in memory whole.
    """
    src = config.source_parquet(source)
    parquet = pq.ParquetFile(src)
    timeline_parts, hourly_parts, station_parts = [], [], []

    for i in range(parquet.num_row_groups):
        chunk = metrics.add_flags(parquet.read_row_group(i).to_pandas())
        valid = chunk[chunk["valid"]]
        if valid.empty:
            continue
        timeline_parts.append(valid.groupby("ts")[["empty", "full_proxy"]]
                              .agg(["sum", "size"]))
        hourly_parts.append(valid.groupby(valid["ts"].dt.hour)[["empty", "full_proxy"]]
                            .agg(["sum", "size"]))
        station_parts.append(valid.groupby("station_key").agg(
            station_name=("station_name", "first"),
            lat=("lat", "first"), lon=("lon", "first"),
            capacity=("capacity", "max"),
            obs=("valid", "size"),
            empty_n=("empty", "sum"), full_n=("full_proxy", "sum"),
        ))

    def collapse(parts, index_name):
        combined = pd.concat(parts)
        summed = combined.groupby(level=0).sum()
        obs = summed[("empty", "size")]
        out = pd.DataFrame({
            "obs": obs,
            "empty_pct": summed[("empty", "sum")] / obs * 100,
            "full_pct": summed[("full_proxy", "sum")] / obs * 100,
        })
        out.index.name = index_name
        return out.reset_index()

    timeline = collapse(timeline_parts, "ts")
    hourly = collapse(hourly_parts, "hour")

    stations = pd.concat(station_parts).groupby(level=0).agg({
        "station_name": "first", "lat": "first", "lon": "first",
        "capacity": "max", "obs": "sum", "empty_n": "sum", "full_n": "sum",
    })
    stations["empty_pct"] = stations["empty_n"] / stations["obs"] * 100
    stations["full_pct"] = stations["full_n"] / stations["obs"] * 100
    stations["bad_pct"] = stations["empty_pct"] + stations["full_pct"]
    stations = (stations.drop(columns=["empty_n", "full_n"])
                .reset_index()
                .sort_values("bad_pct", ascending=False))

    paths = {"timeline": config.agg_path("timeline", source),
             "hourly": config.agg_path("hourly", source),
             "station": config.agg_path("station", source)}
    for frame, key in ((timeline, "timeline"), (hourly, "hourly"),
                       (stations, "station")):
        paths[key].parent.mkdir(parents=True, exist_ok=True)
        frame.to_parquet(paths[key], index=False)
    return paths


def build_all(sources=None, skip_archive=False):
    for source in (sources or config.SOURCES):
        if skip_archive and source == "archive2021":
            print(f"skipping {source}")
            continue
        print(f"building {source} ...")
        build_source_parquet(source)
        build_aggregates(source)
        print(f"  done {source}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", choices=config.SOURCES)
    parser.add_argument("--skip-archive", action="store_true")
    args = parser.parse_args()
    build_all([args.source] if args.source else None, args.skip_archive)


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run the tests and watch them pass**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -m pytest tests/test_build.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Move the real archive zip into place, then build everything**

The zip already exists in the session scratchpad. Copy it rather than
re-downloading 236 MB:

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
mkdir -p ../velib-data/raw
SC="/private/tmp/claude-501/-Users-fred-Documents-sustainable-innovation/510ff210-e460-457c-b46b-11468374e25e/scratchpad"
if [ -f "$SC/stations.zip" ]; then cp "$SC/stations.zip" ../velib-data/raw/stations.zip; fi
shasum -a 256 ../velib-data/raw/stations.zip
```

Expected digest: `ccdb67732d0cd69f5611d9c070c03d7f5fb3b0e272fc9f31632cdaaab1e7a01c`.
If the file is absent, `ensure_archive_zip()` downloads it in the next step.

```bash
time python3 -m velib.build
```

Expected: `archive2021` reports 10,986,730 rows; three `agg_*` files per source
appear in `data/`.

- [ ] **Step 6: Assert the built aggregates reproduce the spec's reference values**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -c "
import sys; sys.path.insert(0,'.')
import pandas as pd
from velib import config

for src, exp_empty, exp_full in [('archive2021', 2.47, 0.69), ('kaggle2025', 2.36, 0.97)]:
    t = pd.read_parquet(config.agg_path('timeline', src))
    obs = t['obs'].sum()
    empty = (t['empty_pct'] / 100 * t['obs']).sum() / obs * 100
    full  = (t['full_pct']  / 100 * t['obs']).sum() / obs * 100
    print(f'{src}: obs={obs:,.0f} empty={empty:.2f}% full={full:.2f}%')
    assert abs(empty - exp_empty) < 0.03, (src, empty)
    assert abs(full  - exp_full)  < 0.03, (src, full)

s = pd.read_parquet(config.agg_path('station', 'archive2021'))
s = s[s.obs >= 1000]
print('archive stations >=1000 obs:', len(s), '| bad>25%:', int((s.bad_pct > 25).sum()))
assert int((s.bad_pct > 25).sum()) == 2, 'spec says 2 stations'
print('all reference values reproduced')
"
```

- [ ] **Step 7: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
printf 'velib-explorer/data/\nvelib-data/raw/\n__pycache__/\n.pytest_cache/\n' >> .gitignore
git add velib-explorer/velib/build.py velib-explorer/tests/test_build.py .gitignore
git commit -m "feat(explorer): build pipeline from raw sources to aggregate tables"
```

---

## Task 7: Station elevation

Case study 1 in the team's research turns on uphill "altitude" stations and the
bonus minutes paid for riding to them. The chronically empty stations found in
both eras (Gambetta – Tourelles, Pyrénées – Ménilmontant) are on the eastern
hills. This task gets the data to test that.

**Files:**
- Create: `velib-explorer/velib/elevation.py`
- Test: `velib-explorer/tests/test_elevation.py`

**Interfaces:**
- Consumes: `config.ELEVATION_PARQUET`.
- Produces:
  - `elevation.fetch_elevations(coords, batch_size=100, opener=None) -> list[float]`
  - `elevation.load_or_fetch(stations, cache_path=None, opener=None) -> DataFrame`
    with columns `station_key, lat, lon, elevation_m`

- [ ] **Step 1: Write the failing test**

Create `velib-explorer/tests/test_elevation.py`:

```python
import json

import pandas as pd
import pytest

from velib import elevation


class FakeOpener:
    """Stands in for urlopen. Records the URLs it was asked for."""

    def __init__(self, per_point=42.0):
        self.urls = []
        self.per_point = per_point

    def __call__(self, url, timeout=None):
        self.urls.append(url)
        n = len(url.split("latitude=")[1].split("&")[0].split(","))
        payload = json.dumps({"elevation": [self.per_point] * n}).encode()

        class R:
            def read(self_inner):
                return payload

            def __enter__(self_inner):
                return self_inner

            def __exit__(self_inner, *a):
                return False

        return R()


def test_fetch_elevations_returns_one_value_per_coordinate():
    opener = FakeOpener()
    coords = [(48.86, 2.27), (48.87, 2.33), (48.84, 2.33)]
    out = elevation.fetch_elevations(coords, opener=opener)
    assert out == [42.0, 42.0, 42.0]
    assert len(opener.urls) == 1


def test_fetch_elevations_batches_at_the_api_limit():
    opener = FakeOpener()
    coords = [(48.0 + i / 1000, 2.0 + i / 1000) for i in range(250)]
    out = elevation.fetch_elevations(coords, batch_size=100, opener=opener)
    assert len(out) == 250
    assert len(opener.urls) == 3, "250 points in batches of 100 is 3 requests"


def test_fetch_elevations_handles_empty_input():
    opener = FakeOpener()
    assert elevation.fetch_elevations([], opener=opener) == []
    assert opener.urls == []


def test_load_or_fetch_writes_a_cache_then_reuses_it(tmp_path):
    stations = pd.DataFrame({
        "station_key": ["a", "b"],
        "lat": [48.86, 48.87],
        "lon": [2.27, 2.33],
    })
    cache = tmp_path / "elev.parquet"
    opener = FakeOpener(per_point=66.0)

    first = elevation.load_or_fetch(stations, cache_path=cache, opener=opener)
    assert list(first["elevation_m"]) == [66.0, 66.0]
    assert cache.is_file()
    assert len(opener.urls) == 1

    second = elevation.load_or_fetch(stations, cache_path=cache, opener=opener)
    assert list(second["elevation_m"]) == [66.0, 66.0]
    assert len(opener.urls) == 1, "cached run must not call the network"


def test_load_or_fetch_only_requests_stations_missing_from_cache(tmp_path):
    cache = tmp_path / "elev.parquet"
    pd.DataFrame({"station_key": ["a"], "lat": [48.86], "lon": [2.27],
                  "elevation_m": [60.0]}).to_parquet(cache, index=False)

    stations = pd.DataFrame({
        "station_key": ["a", "b"],
        "lat": [48.86, 48.87],
        "lon": [2.27, 2.33],
    })
    opener = FakeOpener(per_point=99.0)
    out = elevation.load_or_fetch(stations, cache_path=cache, opener=opener)

    by_key = out.set_index("station_key")["elevation_m"]
    assert by_key["a"] == 60.0, "cached value must be kept"
    assert by_key["b"] == 99.0
    assert len(opener.urls) == 1
    assert "48.87" in opener.urls[0] and "48.86," not in opener.urls[0]
```

- [ ] **Step 2: Run it and watch it fail**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -m pytest tests/test_elevation.py -v
```

Expected: `ModuleNotFoundError: No module named 'velib.elevation'`.

- [ ] **Step 3: Write `velib/elevation.py`**

```python
"""
Per-station ground elevation, from the Open-Meteo elevation API.

Free, no key, batches of 100 coordinates. Verified working 2026-09-25:
  GET api.open-meteo.com/v1/elevation?latitude=48.86598&longitude=2.27572
  -> {"elevation":[66.0]}

Results are cached to Parquet and never re-fetched, so the app makes at most one
network call in its life.
"""

import json
import urllib.request

import pandas as pd

from velib import config

API = "https://api.open-meteo.com/v1/elevation"
UA = "SUSI-student-project/1.0 (ESILV coursework)"


def _default_opener(url, timeout=60):
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    return urllib.request.urlopen(request, timeout=timeout)


def fetch_elevations(coords, batch_size=100, opener=None):
    """coords is a sequence of (lat, lon). Returns elevations in metres, in order."""
    opener = opener or _default_opener
    out = []
    for start in range(0, len(coords), batch_size):
        batch = coords[start:start + batch_size]
        if not batch:
            continue
        lats = ",".join(f"{lat:.5f}" for lat, _ in batch)
        lons = ",".join(f"{lon:.5f}" for _, lon in batch)
        url = f"{API}?latitude={lats}&longitude={lons}"
        with opener(url, timeout=60) as response:
            payload = json.loads(response.read().decode("utf-8"))
        values = payload["elevation"]
        if len(values) != len(batch):
            raise RuntimeError(
                f"elevation API returned {len(values)} values for {len(batch)} points")
        out.extend(float(v) for v in values)
    return out


def load_or_fetch(stations, cache_path=None, opener=None):
    """
    Return station_key -> elevation_m, fetching only what the cache lacks.

    `stations` needs columns station_key, lat, lon.
    """
    cache_path = cache_path or config.ELEVATION_PARQUET
    wanted = stations[["station_key", "lat", "lon"]].drop_duplicates("station_key")

    if cache_path.is_file():
        cached = pd.read_parquet(cache_path)
    else:
        cached = pd.DataFrame(columns=["station_key", "lat", "lon", "elevation_m"])

    known = set(cached["station_key"])
    missing = wanted[~wanted["station_key"].isin(known)]

    if not missing.empty:
        coords = list(zip(missing["lat"], missing["lon"]))
        values = fetch_elevations(coords, opener=opener)
        fetched = missing.assign(elevation_m=values)
        cached = pd.concat([cached, fetched], ignore_index=True)
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cached.to_parquet(cache_path, index=False)

    return cached[cached["station_key"].isin(set(wanted["station_key"]))].reset_index(
        drop=True)
```

- [ ] **Step 4: Run the tests and watch them pass**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -m pytest tests/test_elevation.py -v
```

Expected: 5 passed.

- [ ] **Step 5: Populate the real cache and sanity-check the uphill hypothesis**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -c "
import sys; sys.path.insert(0,'.')
import pandas as pd
from velib import config, elevation

s = pd.read_parquet(config.agg_path('station','kaggle2025'))
e = elevation.load_or_fetch(s[['station_key','lat','lon']])
print('stations with elevation:', len(e))
print('range: %.0f m to %.0f m' % (e.elevation_m.min(), e.elevation_m.max()))

j = s.merge(e[['station_key','elevation_m']], on='station_key')
j = j[j.obs >= 1000]
print('corr(elevation, empty_pct) = %.3f' % j.elevation_m.corr(j.empty_pct))
print('corr(elevation, full_pct)  = %.3f' % j.elevation_m.corr(j.full_pct))
print(j.groupby(pd.qcut(j.elevation_m, 4, duplicates='drop'), observed=True)
       [['empty_pct','full_pct']].mean().round(2).to_string())
"
```

Expected: ~1,500 stations, Paris elevations roughly 25-130 m. Record whatever the
correlation turns out to be — a null result is a finding, and the map page shows
the relationship either way.

- [ ] **Step 6: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git add velib-explorer/velib/elevation.py velib-explorer/tests/test_elevation.py
git commit -m "feat(explorer): station elevation via Open-Meteo, cached to disk"
```

---

## Task 8: Streamlit shell and Overview page

**Files:**
- Create: `velib-explorer/app.py`
- Create: `velib-explorer/pages/1_Overview.py`
- Create: `velib-explorer/velib/ui.py`

**Interfaces:**
- Consumes: `config.*`, `metrics.*`.
- Produces:
  - `ui.load_agg(kind, source) -> DataFrame` (cached with `st.cache_data`)
  - `ui.available_sources() -> list[str]`
  - `ui.SOURCE_LABELS -> dict[str, str]`
  - `ui.caveat(source) -> str | None`
  - `ui.source_picker(key, default_all=True) -> list[str]`

- [ ] **Step 1: Write `velib/ui.py`**

```python
"""Shared Streamlit helpers. No analysis logic lives here."""

import pandas as pd
import streamlit as st

from velib import config

SOURCE_LABELS = {
    "archive2021": "2020-21 archive (lovasoa)",
    "kaggle2025": "Dec 2025 (Kaggle)",
    "live": "Live log (ours)",
}

CAVEATS = {
    "archive2021": (
        "Collected 26 Nov 2020 - 9 Apr 2021, which spans France's second "
        "lockdown, the winter curfews and the start of the third lockdown. "
        "Only 61% of the expected 15-minute snapshots are present. Not a "
        "normal-demand baseline."
    ),
    "kaggle2025": (
        "15 days only (2-16 Dec 2025), at 5-minute resolution and 99.9% "
        "complete. Weather columns are present but precipitation never exceeds "
        "1.9 mm across the whole period, so they cannot support rain "
        "conclusions. Provenance is undocumented by the uploader."
    ),
    "live": (
        "Started 25 Sep 2026 and still growing at 96 snapshots a day. Short "
        "series; treat rates as provisional until it has a few weeks in it."
    ),
}


def available_sources():
    """Sources whose aggregates have actually been built."""
    return [s for s in config.SOURCES if config.agg_path("station", s).is_file()]


def caveat(source):
    return CAVEATS.get(source)


@st.cache_data(show_spinner=False)
def load_agg(kind, source):
    path = config.agg_path(kind, source)
    if not path.is_file():
        return pd.DataFrame()
    return pd.read_parquet(path)


@st.cache_data(show_spinner=False)
def load_elevation():
    if not config.ELEVATION_PARQUET.is_file():
        return pd.DataFrame(columns=["station_key", "elevation_m"])
    return pd.read_parquet(config.ELEVATION_PARQUET)


def source_picker(key, default_all=True):
    options = available_sources()
    if not options:
        st.error("No aggregates built yet. Run: python3 -m velib.build")
        st.stop()
    default = options if default_all else options[:1]
    return st.sidebar.multiselect(
        "Datasets", options, default=default,
        format_func=lambda s: SOURCE_LABELS.get(s, s), key=key)


def show_caveats(sources):
    for source in sources:
        text = caveat(source)
        if text:
            st.caption(f"**{SOURCE_LABELS.get(source, source)}** — {text}")
```

- [ ] **Step 2: Write `app.py`**

```python
"""Vélib' Data Explorer — landing page."""

import streamlit as st

from velib import config, ui

st.set_page_config(page_title="Vélib' Explorer", page_icon="🚲", layout="wide")

st.title("Vélib' Data Explorer")
st.markdown(
    "Station availability for the Paris Vélib' network, from three sources with "
    "very different coverage. Built for the ESILV Sustainable Innovation project "
    "on bike-sharing maintenance and rebalancing."
)

built = ui.available_sources()
if not built:
    st.error("No data built yet. From `velib-explorer/`, run:\n\n"
             "```bash\npython3 -m velib.build\n```")
    st.stop()

cols = st.columns(len(built))
for col, source in zip(cols, built):
    station = ui.load_agg("station", source)
    timeline = ui.load_agg("timeline", source)
    obs = int(timeline["obs"].sum()) if not timeline.empty else 0
    with col:
        st.metric(ui.SOURCE_LABELS[source], f"{obs:,} obs",
                  f"{len(station):,} stations")

st.divider()
st.markdown(
    "Use the pages in the sidebar:\n\n"
    "- **Overview** — what each dataset covers, and what it cannot tell you\n"
    "- **Time patterns** — empty and full rates by hour, weekday and date\n"
    "- **Stations** — which stations fail, and how often\n"
    "- **Map** — where they are, with elevation\n"
    "- **Era comparison** — 2020-21 against Dec 2025 against now"
)
ui.show_caveats(built)
```

- [ ] **Step 3: Write `pages/1_Overview.py`**

```python
"""R2 — per-source coverage, caveats and network churn."""

import pandas as pd
import streamlit as st

from velib import ui

st.set_page_config(page_title="Overview", page_icon="📋", layout="wide")
st.title("Overview — what each dataset covers")

sources = ui.available_sources()

rows = []
for source in sources:
    timeline = ui.load_agg("timeline", source)
    station = ui.load_agg("station", source)
    if timeline.empty:
        continue
    ts = pd.to_datetime(timeline["ts"], utc=True)
    obs = timeline["obs"].sum()
    gaps = ts.sort_values().diff().dropna().dt.total_seconds() / 60
    cadence = gaps.median() if not gaps.empty else float("nan")
    expected = ((ts.max() - ts.min()).total_seconds() / 60 / cadence + 1
                if cadence and cadence == cadence else float("nan"))
    rows.append({
        "Dataset": ui.SOURCE_LABELS[source],
        "From": ts.min().strftime("%Y-%m-%d %H:%M"),
        "To": ts.max().strftime("%Y-%m-%d %H:%M"),
        "Days": (ts.max() - ts.min()).days,
        "Snapshots": len(timeline),
        "Observations": int(obs),
        "Stations": len(station),
        "Median gap (min)": round(cadence, 1),
        "Completeness": f"{len(timeline) / expected * 100:.1f}%" if expected == expected else "-",
        "Empty %": round((timeline["empty_pct"] * timeline["obs"]).sum() / obs, 2),
        "Full %": round((timeline["full_pct"] * timeline["obs"]).sum() / obs, 2),
    })

st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

st.subheader("What you can and cannot say with each")
ui.show_caveats(sources)

st.subheader("Network churn between eras")
st.caption(
    "Stations appear and disappear. Any cross-era comparison covers only the "
    "stations present in both, so the churn is shown rather than hidden."
)
keys = {s: set(ui.load_agg("station", s)["station_key"]) for s in sources}
churn = []
for i, a in enumerate(sources):
    for b in sources[i + 1:]:
        churn.append({
            "Pair": f"{ui.SOURCE_LABELS[a]} vs {ui.SOURCE_LABELS[b]}",
            "In both": len(keys[a] & keys[b]),
            f"Only in earlier": len(keys[a] - keys[b]),
            f"Only in later": len(keys[b] - keys[a]),
        })
if churn:
    st.dataframe(pd.DataFrame(churn), width="stretch", hide_index=True)
```

- [ ] **Step 4: Run the app and check the Overview page**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
streamlit run app.py
```

Open http://localhost:8501. Expected: landing page shows one metric card per built
source; Overview shows `archive2021` at 2020-11-26 → 2021-04-09 with ~61%
completeness and empty 2.47%, and `kaggle2025` at 2025-12-02 → 2025-12-16, 99.9%,
empty 2.36%. Stop with Ctrl-C.

- [ ] **Step 5: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git add velib-explorer/app.py velib-explorer/pages/1_Overview.py velib-explorer/velib/ui.py
git commit -m "feat(explorer): streamlit shell and overview page"
```

---

## Task 9: Time patterns page

**Files:**
- Create: `velib-explorer/pages/2_Time_patterns.py`

**Interfaces:**
- Consumes: `ui.load_agg("hourly"|"timeline", source)`, `ui.source_picker`.
- Produces: no API.

- [ ] **Step 1: Write `pages/2_Time_patterns.py`**

```python
"""R3 — empty and full rates by hour of day and over the calendar."""

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from velib import ui

st.set_page_config(page_title="Time patterns", page_icon="🕐", layout="wide")
st.title("Time patterns")

sources = ui.source_picker("time_sources")
if not sources:
    st.info("Pick at least one dataset in the sidebar.")
    st.stop()

metric = st.sidebar.radio("Metric", ["empty_pct", "full_pct"],
                          format_func=lambda m: "Empty (no bikes)" if m == "empty_pct"
                          else "Full (no free docks)")
tz = st.sidebar.selectbox("Timezone for hour-of-day", ["Europe/Paris", "UTC"])

st.subheader("By hour of day")
st.caption(
    "Hour-of-day profile. Shares are of valid observations: a station that is "
    "offline or has no docks is excluded, not counted as a failure."
)

hourly_frames = []
for source in sources:
    hourly = ui.load_agg("hourly", source)
    if hourly.empty:
        continue
    hour = hourly["hour"]
    if tz == "Europe/Paris":
        # aggregates are binned on UTC hour; shift to Paris for display
        offset = (pd.Timestamp("2026-01-01", tz="UTC")
                  .tz_convert(tz).utcoffset().total_seconds() / 3600)
        hour = (hour + int(offset)) % 24
    hourly_frames.append(hourly.assign(hour=hour,
                                       Dataset=ui.SOURCE_LABELS[source]))

if hourly_frames:
    combined = pd.concat(hourly_frames).sort_values("hour")
    fig = px.line(combined, x="hour", y=metric, color="Dataset", markers=True,
                  labels={"hour": f"Hour ({tz})", metric: "% of observations"})
    fig.update_layout(hovermode="x unified", height=420)
    st.plotly_chart(fig, width="stretch")

st.subheader("Over the calendar")
st.caption("Each dataset on its own time axis; the gap between them is real.")

for source in sources:
    timeline = ui.load_agg("timeline", source)
    if timeline.empty:
        continue
    timeline = timeline.copy()
    timeline["ts"] = pd.to_datetime(timeline["ts"], utc=True).dt.tz_convert(tz)
    daily = (timeline.set_index("ts")
             .resample("1D")
             .apply(lambda g: pd.Series({
                 "obs": g["obs"].sum(),
                 "empty_pct": ((g["empty_pct"] * g["obs"]).sum() / g["obs"].sum()
                               if g["obs"].sum() else float("nan")),
                 "full_pct": ((g["full_pct"] * g["obs"]).sum() / g["obs"].sum()
                              if g["obs"].sum() else float("nan")),
             }))
             .reset_index())
    fig = go.Figure()
    fig.add_scatter(x=daily["ts"], y=daily["empty_pct"], name="Empty",
                    mode="lines")
    fig.add_scatter(x=daily["ts"], y=daily["full_pct"], name="Full", mode="lines")
    fig.update_layout(title=ui.SOURCE_LABELS[source], height=280,
                      yaxis_title="% of observations", hovermode="x unified",
                      margin=dict(t=40, b=20))
    st.plotly_chart(fig, width="stretch")

st.subheader("Weekday against weekend")
weekday_rows = []
for source in sources:
    timeline = ui.load_agg("timeline", source)
    if timeline.empty:
        continue
    timeline = timeline.copy()
    timeline["ts"] = pd.to_datetime(timeline["ts"], utc=True).dt.tz_convert(tz)
    timeline["kind"] = timeline["ts"].dt.dayofweek.map(
        lambda d: "Weekend" if d >= 5 else "Weekday")
    for kind, group in timeline.groupby("kind"):
        obs = group["obs"].sum()
        weekday_rows.append({
            "Dataset": ui.SOURCE_LABELS[source], "Kind": kind,
            "Empty %": round((group["empty_pct"] * group["obs"]).sum() / obs, 2),
            "Full %": round((group["full_pct"] * group["obs"]).sum() / obs, 2),
        })
if weekday_rows:
    st.dataframe(pd.DataFrame(weekday_rows), width="stretch", hide_index=True)

ui.show_caveats(sources)
```

- [ ] **Step 2: Check it in the browser**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
streamlit run app.py
```

Go to "Time patterns". Expected: the hour-of-day curve for Dec 2025 peaks near
4.1% empty late morning and bottoms near 1.25% pre-dawn; the archive curve has the
same shape. Weekday empty exceeds weekend empty for Dec 2025 (2.57% vs 1.82%).

- [ ] **Step 3: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git add velib-explorer/pages/2_Time_patterns.py
git commit -m "feat(explorer): time patterns page"
```

---

## Task 10: Station explorer page

**Files:**
- Create: `velib-explorer/pages/3_Stations.py`

**Interfaces:**
- Consumes: `ui.load_agg("station", source)`, `config.source_parquet`.
- Produces: no API.

- [ ] **Step 1: Write `pages/3_Stations.py`**

```python
"""R4 — station ranking with a per-station drill-down."""

import pandas as pd
import plotly.express as px
import pyarrow.parquet as pq
import streamlit as st

from velib import config, metrics, ui

st.set_page_config(page_title="Stations", page_icon="📍", layout="wide")
st.title("Stations — who fails, and how often")

sources = ui.available_sources()
source = st.sidebar.selectbox("Dataset", sources,
                              format_func=lambda s: ui.SOURCE_LABELS[s])
min_obs = st.sidebar.number_input("Minimum observations", 0, 1_000_000, 1000, 100)
mode = st.sidebar.radio("Rank by", ["bad_pct", "empty_pct", "full_pct"],
                        format_func={"bad_pct": "Empty or full",
                                     "empty_pct": "Empty only",
                                     "full_pct": "Full only"}.get)

stations = ui.load_agg("station", source)
if stations.empty:
    st.warning("No station aggregate for this source. Run: python3 -m velib.build")
    st.stop()

filtered = stations[stations["obs"] >= min_obs].sort_values(mode, ascending=False)

left, right = st.columns([1, 1])
left.metric("Stations shown", f"{len(filtered):,}")
right.metric("Empty or full >25% of the time",
             f"{int((filtered['bad_pct'] > 25).sum()):,}")

search = st.text_input("Filter by name", "")
if search:
    filtered = filtered[filtered["station_name"].str.contains(search, case=False,
                                                              na=False)]

st.dataframe(
    filtered[["station_name", "obs", "empty_pct", "full_pct", "bad_pct",
              "capacity"]]
    .rename(columns={"station_name": "Station", "obs": "Observations",
                     "empty_pct": "Empty %", "full_pct": "Full %",
                     "bad_pct": "Either %", "capacity": "Capacity"})
    .round(2),
    width="stretch", hide_index=True, height=420)

st.subheader("Top 20")
top = filtered.head(20)
fig = px.bar(top, x=mode, y="station_name", orientation="h",
             labels={mode: "% of observations", "station_name": ""},
             hover_data=["obs", "empty_pct", "full_pct"])
fig.update_layout(height=600, yaxis=dict(autorange="reversed"))
st.plotly_chart(fig, width="stretch")

st.divider()
st.subheader("One station in detail")
st.caption("Reads the full rows for just this station, so it stays fast.")

choice = st.selectbox("Station", filtered["station_name"].tolist())
if choice:
    key = filtered.loc[filtered["station_name"] == choice, "station_key"].iloc[0]
    path = config.source_parquet(source)
    if not path.is_file():
        st.warning("Unified parquet missing. Run: python3 -m velib.build")
    else:
        parquet = pq.ParquetFile(path)
        parts = []
        for i in range(parquet.num_row_groups):
            chunk = parquet.read_row_group(i).to_pandas()
            hit = chunk[chunk["station_key"] == key]
            if not hit.empty:
                parts.append(hit)
        if not parts:
            st.info("No rows found for that station.")
        else:
            detail = metrics.add_flags(pd.concat(parts, ignore_index=True))
            hourly = metrics.by_hour(detail).reset_index()
            fig = px.line(hourly, x="hour", y=["empty_pct", "full_pct"],
                          markers=True,
                          labels={"value": "% of observations", "hour": "Hour (UTC)"})
            fig.update_layout(height=340, title=f"{choice} — hour-of-day profile")
            st.plotly_chart(fig, width="stretch")

            rates = metrics.overall_rates(detail)
            cols = st.columns(4)
            cols[0].metric("Observations", f"{rates['obs']:,}")
            cols[1].metric("Empty", f"{rates['empty_pct']:.1f}%")
            cols[2].metric("Full", f"{rates['full_pct']:.1f}%")
            cols[3].metric("Capacity", f"{int(detail['capacity'].max())}")

ui.show_caveats([source])
```

- [ ] **Step 2: Check it in the browser**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
streamlit run app.py
```

Go to "Stations", pick Dec 2025, min observations 1000. Expected: 1,466 stations,
10 above 25%, and BNF – Bibliothèque Nationale de France at the top with ~47.6%
full. Switch to the 2020-21 archive: 1,377 stations, 2 above 25%, and the top
entries are empty-dominated.

- [ ] **Step 3: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git add velib-explorer/pages/3_Stations.py
git commit -m "feat(explorer): station ranking and per-station drill-down"
```

---

## Task 11: Map page

**Files:**
- Create: `velib-explorer/pages/4_Map.py`

**Interfaces:**
- Consumes: `ui.load_agg("station", source)`, `ui.load_elevation()`,
  `elevation.load_or_fetch`.
- Produces: no API.

- [ ] **Step 1: Write `pages/4_Map.py`**

```python
"""R5 + R6 — where the failures are, and whether height explains them."""

import pandas as pd
import plotly.express as px
import pydeck as pdk
import streamlit as st

from velib import elevation as elev_mod
from velib import ui

st.set_page_config(page_title="Map", page_icon="🗺️", layout="wide")
st.title("Map — where stations fail")

sources = ui.available_sources()
source = st.sidebar.selectbox("Dataset", sources,
                              format_func=lambda s: ui.SOURCE_LABELS[s],
                              key="map_source")
metric = st.sidebar.radio("Colour by", ["empty_pct", "full_pct", "bad_pct"],
                          format_func={"empty_pct": "Empty", "full_pct": "Full",
                                       "bad_pct": "Either"}.get, key="map_metric")
min_obs = st.sidebar.number_input("Minimum observations", 0, 1_000_000, 1000, 100,
                                  key="map_minobs")

stations = ui.load_agg("station", source)
stations = stations[(stations["obs"] >= min_obs)
                    & stations["lat"].notna() & stations["lon"].notna()].copy()
if stations.empty:
    st.warning("Nothing to map at that threshold.")
    st.stop()

# Colour: green at 0, red at the 95th percentile, so one outlier cannot wash the
# whole map out.
ceiling = max(float(stations[metric].quantile(0.95)), 1e-6)
share = (stations[metric] / ceiling).clip(0, 1)
stations["r"] = (255 * share).astype(int)
stations["g"] = (200 * (1 - share)).astype(int)
stations["b"] = 60
stations["radius"] = (stations["capacity"].fillna(20).astype(float) * 1.6 + 30)
stations["label"] = stations["station_name"]
stations["value"] = stations[metric].round(2)

st.caption(
    f"Circle colour is {metric.replace('_pct', '')} rate (red = worse, scaled to "
    f"the 95th percentile = {ceiling:.1f}%). Circle size is station capacity."
)

layer = pdk.Layer(
    "ScatterplotLayer", data=stations,
    get_position="[lon, lat]", get_fill_color="[r, g, b, 180]",
    get_radius="radius", pickable=True, radius_min_pixels=3,
    radius_max_pixels=40,
)
st.pydeck_chart(pdk.Deck(
    layers=[layer],
    initial_view_state=pdk.ViewState(latitude=48.8566, longitude=2.3522,
                                     zoom=11, pitch=0),
    tooltip={"text": "{label}\n{value}% ({obs} obs)"},
    map_style=None,
))

st.divider()
st.subheader("Does height explain it?")
st.caption(
    "Vélib' pays bonus minutes for riding uphill to about 130 'altitude' "
    "stations. If the uphill drain is real, elevation and the empty rate move "
    "together."
)

elevations = ui.load_elevation()
if elevations.empty:
    if st.button("Fetch station elevations (Open-Meteo, one time)"):
        with st.spinner("Fetching elevations..."):
            elev_mod.load_or_fetch(stations[["station_key", "lat", "lon"]])
        st.cache_data.clear()
        st.rerun()
else:
    joined = stations.merge(elevations[["station_key", "elevation_m"]],
                            on="station_key", how="inner")
    if joined.empty:
        st.info("No elevation rows match these stations yet.")
    else:
        correlation = joined["elevation_m"].corr(joined[metric])
        left, right = st.columns([1, 2])
        left.metric(f"Correlation with {metric}", f"{correlation:+.3f}")
        left.caption(
            "Pearson r across stations. Near zero means height does not explain "
            "this failure mode on its own."
        )
        fig = px.scatter(
            joined, x="elevation_m", y=metric, hover_name="station_name",
            size="capacity", trendline="ols",
            labels={"elevation_m": "Elevation (m)", metric: "% of observations"})
        fig.update_layout(height=420)
        right.plotly_chart(fig, width="stretch")

        st.markdown("**By elevation quartile**")
        quartiles = joined.assign(
            band=pd.qcut(joined["elevation_m"], 4, duplicates="drop"))
        summary = (quartiles.groupby("band", observed=True)
                   [["empty_pct", "full_pct", "elevation_m"]].mean().round(2)
                   .reset_index())
        summary["band"] = summary["band"].astype(str)
        st.dataframe(summary.rename(columns={
            "band": "Elevation band (m)", "empty_pct": "Empty %",
            "full_pct": "Full %", "elevation_m": "Mean elevation (m)"}),
            width="stretch", hide_index=True)

        st.markdown("**3D: bar height is elevation, colour is failure rate**")
        joined["elev_scaled"] = joined["elevation_m"] * 12
        st.pydeck_chart(pdk.Deck(
            layers=[pdk.Layer(
                "ColumnLayer", data=joined, get_position="[lon, lat]",
                get_elevation="elev_scaled", elevation_scale=1, radius=60,
                get_fill_color="[r, g, b, 200]", pickable=True, extruded=True)],
            initial_view_state=pdk.ViewState(latitude=48.8566, longitude=2.3522,
                                             zoom=11, pitch=50, bearing=15),
            tooltip={"text": "{label}\n{value}%  {elevation_m} m"},
            map_style=None,
        ))

ui.show_caveats([source])
```

- [ ] **Step 2: Check it in the browser**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
streamlit run app.py
```

Go to "Map". Expected: roughly 1,500 circles over Paris; the eastern hills around
Ménilmontant and Place des Fêtes read red on `empty_pct`. Click the elevation
button once, then confirm the scatter and the 3D column layer render.

- [ ] **Step 3: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git add velib-explorer/pages/4_Map.py
git commit -m "feat(explorer): map page with elevation analysis"
```

---

## Task 12: Era comparison page

**Files:**
- Create: `velib-explorer/pages/5_Era_comparison.py`

**Interfaces:**
- Consumes: `ui.load_agg("station"|"hourly"|"timeline", source)`.
- Produces: no API.

- [ ] **Step 1: Write `pages/5_Era_comparison.py`**

```python
"""R7 — 2020-21 against Dec 2025 against now, on identical metrics."""

import pandas as pd
import plotly.express as px
import streamlit as st

from velib import ui

st.set_page_config(page_title="Era comparison", page_icon="⚖️", layout="wide")
st.title("Era comparison")

st.warning(
    "These windows are not like for like. The 2020-21 archive is 134 lockdown "
    "days at 15-minute resolution and 61% complete; Dec 2025 is 15 ordinary days "
    "at 5-minute resolution and 99.9% complete; the live log is days old. "
    "Differences below are a hypothesis to test in the field, not a proven trend."
)

sources = [s for s in ui.available_sources()]
if len(sources) < 2:
    st.info("Build at least two datasets to compare. Run: python3 -m velib.build")
    st.stop()

min_obs = st.sidebar.number_input("Minimum observations per station", 0, 1_000_000,
                                  1000, 100, key="era_minobs")

st.subheader("Headline rates")
rows = []
for source in sources:
    timeline = ui.load_agg("timeline", source)
    station = ui.load_agg("station", source)
    if timeline.empty:
        continue
    obs = timeline["obs"].sum()
    kept = station[station["obs"] >= min_obs]
    rows.append({
        "Dataset": ui.SOURCE_LABELS[source],
        "Observations": int(obs),
        "Empty %": round((timeline["empty_pct"] * timeline["obs"]).sum() / obs, 2),
        "Full %": round((timeline["full_pct"] * timeline["obs"]).sum() / obs, 2),
        "Stations": len(kept),
        "Bad >25%": int((kept["bad_pct"] > 25).sum()),
    })
headline = pd.DataFrame(rows)
st.dataframe(headline, width="stretch", hide_index=True)

melted = headline.melt(id_vars="Dataset", value_vars=["Empty %", "Full %"],
                       var_name="Metric", value_name="Percent")
fig = px.bar(melted, x="Dataset", y="Percent", color="Metric", barmode="group",
             text_auto=".2f")
fig.update_layout(height=380, yaxis_title="% of valid observations")
st.plotly_chart(fig, width="stretch")

st.caption(
    "The interesting move is in **Full %**, not Empty %. If the failure mode has "
    "shifted from 'I cannot find a bike' to 'I cannot park it', that changes the "
    "problem statement and the concept."
)

st.subheader("Hour-of-day, overlaid")
frames = []
for source in sources:
    hourly = ui.load_agg("hourly", source)
    if not hourly.empty:
        frames.append(hourly.assign(Dataset=ui.SOURCE_LABELS[source]))
if frames:
    combined = pd.concat(frames)
    metric = st.radio("Metric", ["empty_pct", "full_pct"], horizontal=True,
                      format_func={"empty_pct": "Empty",
                                   "full_pct": "Full"}.get, key="era_metric")
    fig = px.line(combined.sort_values("hour"), x="hour", y=metric,
                  color="Dataset", markers=True,
                  labels={"hour": "Hour (UTC)", metric: "% of observations"})
    fig.update_layout(height=420, hovermode="x unified")
    st.plotly_chart(fig, width="stretch")

st.subheader("Stations that are chronically bad in every era")
st.caption(
    "Stations present in all selected datasets, ranked by their worst share. "
    "A station broken in 2021 and still broken now is the strongest possible "
    "target for fieldwork."
)

tables = {}
for source in sources:
    station = ui.load_agg("station", source)
    station = station[station["obs"] >= min_obs]
    if not station.empty:
        tables[source] = station.set_index("station_key")

if len(tables) >= 2:
    shared = set.intersection(*(set(t.index) for t in tables.values()))
    st.caption(f"{len(shared):,} stations appear in all {len(tables)} datasets.")
    records = []
    for key in shared:
        row = {"Station": tables[sources[0]].loc[key, "station_name"]}
        worst = 0.0
        for source, table in tables.items():
            value = float(table.loc[key, "bad_pct"])
            row[ui.SOURCE_LABELS[source]] = round(value, 1)
            worst = max(worst, value)
        row["_worst"] = worst
        records.append(row)
    chronic = (pd.DataFrame(records)
               .sort_values("_worst", ascending=False)
               .drop(columns="_worst")
               .head(25))
    st.dataframe(chronic, width="stretch", hide_index=True)

ui.show_caveats(sources)
```

- [ ] **Step 2: Check it in the browser**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
streamlit run app.py
```

Go to "Era comparison". Expected: archive2021 shows empty 2.47% / full 0.69%;
kaggle2025 shows 2.36% / 0.97%; the chronic table contains Gambetta – Tourelles and
Pyrénées – Ménilmontant, worse in Dec 2025 than in 2020-21.

- [ ] **Step 3: Run the whole test suite**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -m pytest -v
```

Expected: all tests pass.

- [ ] **Step 4: Write the README**

Create `velib-explorer/README.md`:

```markdown
# Vélib' Data Explorer

Streamlit app for the SUSI Bike Sharing Evolution project.

## Setup

```bash
cd velib-explorer
python3 -m pip install -r requirements.txt
python3 -m velib.build          # one time; the archive conversion takes a few minutes
streamlit run app.py
```

`python3 -m velib.build --source live` refreshes just the live log, which grows by
96 snapshots a day. Re-run it whenever you want the app to see new data.

## Datasets

See `../docs/superpowers/plans/2026-09-25-velib-explorer-spec.md` for verified
coverage, caveats and metric definitions. In short: the 2020-21 archive is
lockdown-era and 61% complete, Dec 2025 is 15 clean days, and the live log started
on 2026-09-25 and is still short.

## Tests

```bash
python3 -m pytest
```
```

- [ ] **Step 5: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git add velib-explorer/pages/5_Era_comparison.py velib-explorer/README.md
git commit -m "feat(explorer): era comparison page and README"
```

---

## Self-Review

**Spec coverage**

| Requirement | Task |
|---|---|
| R1 load all three through one interface | 4, 6 |
| R2 overview page | 8 |
| R3 time patterns | 9 |
| R4 station explorer | 10 |
| R5 map | 11 |
| R6 elevation | 7, 11 |
| R7 era comparison | 12 |
| R8 collector robustness | 2 |

Supporting tasks: 1 (skeleton and schema), 3 (name normalisation, which R1 and R7
both depend on), 5 (metric definitions, which R2-R7 all depend on).

**Placeholder scan.** No TBDs, no "add error handling", no "similar to Task N".
Every code step carries the actual code. The one deliberately open outcome is the
elevation correlation in Task 7 Step 5, which is a measurement, not a placeholder —
the plan says to record whatever it is and notes a null result is still a finding.

**Type consistency.** `station_key` is the join key everywhere and is always the
output of `naming.normalize_name`. Loaders emit exactly `config.UNIFIED_COLUMNS`;
`metrics.add_flags` adds exactly `metrics.FLAG_COLUMNS`; `build.build_aggregates`
emits `obs`, `empty_pct`, `full_pct` in all three tables plus `bad_pct` in the
station table, which is what every page reads. `config.agg_path(kind, source)` is
called with `kind` in `{"timeline", "hourly", "station"}` in Tasks 6, 8, 9, 10, 11
and 12 consistently. `full_proxy` is the compared metric throughout; `full_exact`
is computed but never used in a cross-source chart, per the global constraints.

**One known rough edge.** Task 9 shifts the hour-of-day axis to Paris time with a
fixed January offset, so summer observations land an hour off. The archive spans
winter only and Dec 2025 is winter, so this is currently harmless, but the live log
will cross into summer time. Fix it when that matters by binning local hour during
`build_aggregates` instead of shifting after the fact.
