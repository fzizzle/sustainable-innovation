# Broken-bike Detector Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Produce a ranked list of stations for mechanics' morning rounds from public GBFS data alone, combining the dock gap with a Kaspi-style staleness score, validated blind against Lyon's published disabled-bike labels.

**Architecture:** A high-cadence poller writes one row per station per poll into daily Parquet, for Paris (unlabelled, the target) and Lyon (labelled, the test set). Consecutive snapshots of a station are differenced into rental events; rental events give per-station hourly demand rates; demand rates plus the time since the last rental give a staleness probability; that is blended with the dock gap into a ranking. The ranking is scored on Lyon against `num_vehicles_disabled` and must beat random, gap-alone and staleness-alone baselines.

**Tech Stack:** Python 3.14, pandas 3.0.5, pyarrow 25.0.1, Streamlit 1.64, Plotly 7.1, pytest 9.1. No new dependencies.

**Spec:** `docs/superpowers/plans/2026-09-29-broken-bike-detector-spec.md`

## Global Constraints

- **Python 3.14, pandas 3.0.5, pyarrow 25.0.1** — already installed; add no new dependencies.
- **Work inside the existing `velib-explorer/` package**, following its established patterns: a module per responsibility in `velib/`, a numbered page in `pages/`, a test module per source module in `tests/`.
- **TLS**: this machine's python.org build ships no CA file. Reuse `velib-data/cacert.pem` via the existing `elevation._ssl_context()` pattern. Never patch the interpreter.
- **Paris endpoint**: `https://velib-metropole-opendata.smovengo.cloud/opendata/Velib_Metropole/` — the `smoove.pro` host in older code is dead.
- **Lyon endpoint**: `https://api.cyclocity.fr/contracts/lyon/gbfs/v3/`
- **User-Agent on every request**: `SUSI-student-project/1.0 (ESILV coursework)`
- **Never read `num_vehicles_disabled` or `num_docks_disabled` in any scoring path.** They are the test set. Only `validate.py` may read them. A subagent that uses them in `detect.py` has invalidated the entire result.
- **Every threshold is a named parameter with a default**, not a literal inside a function body.
- **Reference values that must reproduce** (from the spec, measured 2026-09-29): Lyon 465 stations, 9,660 total docks, positive dock gap ≈ 685, labelled disabled ≈ 334, gap/label ratio ≈ 2.0. These drift live; assert on the ratio being between 1.5 and 3.0, not on exact counts.
- **Commit after every task** with `Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>` as the final line.

---

## File Structure

| File | Responsibility |
|---|---|
| `velib-explorer/velib/feeds.py` | One adapter per city. Fetch `station_information` + `station_status`, parse either GBFS dialect, emit the common snapshot schema. The only module that knows about JSON shapes. |
| `velib-explorer/velib/poller.py` | Loop: call `feeds`, append to `data/snapshots/<city>/<date>.parquet`. Crash-safe, resumable, idempotent per timestamp. |
| `velib-explorer/velib/rentals.py` | Difference consecutive snapshots of a station into rental / return / ambiguous events, with exposure windows. |
| `velib-explorer/velib/demand.py` | Per-station per-hour rental rate from events + exposure, with empirical-Bayes shrinkage toward the network mean. |
| `velib-explorer/velib/detect.py` | Staleness score, gap score, blended ranking. **Never touches disabled counts.** |
| `velib-explorer/velib/validate.py` | Lyon-only. precision@k and the three baselines. The only module allowed to read labels. |
| `velib-explorer/pages/6_Broken_bikes.py` | The morning list, the map, and the validation panel. |
| `velib-explorer/tests/test_feeds.py` | Dialect parsing, both cities, on captured fixtures. |
| `velib-explorer/tests/test_rentals.py` | Event inference including the ambiguous cases. |
| `velib-explorer/tests/test_demand.py` | Rate estimation, censoring, shrinkage. |
| `velib-explorer/tests/test_detect.py` | Scoring maths and the no-labels-leaked guarantee. |
| `velib-explorer/tests/test_validate.py` | precision@k and baselines. |
| `velib-explorer/tests/fixtures/` | Captured real feed responses, trimmed. |

**Snapshot schema** — every adapter emits exactly these columns, in this order:

```
ts              timestamp[us, UTC]   poll wall-clock, identical for all rows of one poll
city            string               'paris' | 'lyon'
station_id      string               feed-native id, always a string
station_name    string
lat             float64
lon             float64
capacity        int32
mechanical      int32                nullable
ebike           int32                nullable
bikes           int32                total available, authoritative over the split
docks_free      int32
disabled_bikes  int32                nullable; Lyon only, NEVER used in scoring
disabled_docks  int32                nullable; Lyon only, NEVER used in scoring
is_installed    bool
is_renting      bool
is_returning    bool
last_reported   timestamp[us, UTC]   the feed's own freshness stamp
```

---

### Task 1: Feed adapters for both GBFS dialects

**Files:**
- Create: `velib-explorer/velib/feeds.py`
- Create: `velib-explorer/tests/test_feeds.py`
- Create: `velib-explorer/tests/fixtures/paris_status.json`, `paris_information.json`, `lyon_status.json`, `lyon_information.json`

**Interfaces:**
- Consumes: `velib.config` (for `RAW_DIR`, the CA bundle location)
- Produces:
  - `SNAPSHOT_COLUMNS: tuple[str, ...]` — the schema above, in order
  - `snapshot_schema() -> pyarrow.Schema`
  - `CITIES: dict[str, CityFeed]` keyed `'paris'`, `'lyon'`
  - `fetch_snapshot(city: str, now: datetime | None = None, opener=None) -> pandas.DataFrame`
  - `parse_paris(information: dict, status: dict, now: datetime) -> pandas.DataFrame`
  - `parse_lyon(information: dict, status: dict, now: datetime) -> pandas.DataFrame`

- [ ] **Step 1: Capture real fixtures**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
mkdir -p tests/fixtures
P="https://velib-metropole-opendata.smovengo.cloud/opendata/Velib_Metropole"
L="https://api.cyclocity.fr/contracts/lyon/gbfs/v3"
curl -sS --max-time 45 "$P/station_information.json" -o /tmp/pi.json
curl -sS --max-time 45 "$P/station_status.json"      -o /tmp/ps.json
curl -sS --max-time 45 "$L/station_information.json" -o /tmp/li.json
curl -sS --max-time 45 "$L/station_status.json"      -o /tmp/ls.json
python3 - <<'PY'
import json
# Trim to 40 stations each so fixtures stay readable, keeping ids aligned.
for src, dst, n in [("/tmp/pi.json","tests/fixtures/paris_information.json",40),
                    ("/tmp/ps.json","tests/fixtures/paris_status.json",40),
                    ("/tmp/li.json","tests/fixtures/lyon_information.json",40),
                    ("/tmp/ls.json","tests/fixtures/lyon_status.json",40)]:
    d = json.load(open(src))
    d["data"]["stations"] = d["data"]["stations"][:n]
    json.dump(d, open(dst,"w"), ensure_ascii=False, indent=1)
    print(dst, len(d["data"]["stations"]))
PY
```

Verify each fixture is non-empty and that the Paris and Lyon status files contain
the type-split fields (`num_bikes_available_types` and `vehicle_types_available`
respectively). If the Paris and Lyon station id sets do not overlap between the
information and status fixtures, raise `n` until they do.

- [ ] **Step 2: Write the failing test**

```python
# velib-explorer/tests/test_feeds.py
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

from velib import feeds

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 9, 29, 12, 0, tzinfo=timezone.utc)


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_schema_is_the_agreed_column_order():
    assert feeds.SNAPSHOT_COLUMNS[:4] == ("ts", "city", "station_id", "station_name")
    assert "disabled_bikes" in feeds.SNAPSHOT_COLUMNS
    assert "last_reported" in feeds.SNAPSHOT_COLUMNS


def test_paris_parses_to_the_common_schema():
    df = feeds.parse_paris(load("paris_information.json"),
                           load("paris_status.json"), NOW)
    assert list(df.columns) == list(feeds.SNAPSHOT_COLUMNS)
    assert (df["city"] == "paris").all()
    assert (df["ts"] == pd.Timestamp(NOW)).all()
    assert df["station_id"].map(type).eq(str).all(), "ids must be strings in both cities"
    assert len(df) > 0


def test_paris_has_no_disabled_labels():
    """Velib publishes none. They must be null, not zero, or Paris would look perfect."""
    df = feeds.parse_paris(load("paris_information.json"),
                           load("paris_status.json"), NOW)
    assert df["disabled_bikes"].isna().all()
    assert df["disabled_docks"].isna().all()


def test_paris_unpacks_the_type_split():
    df = feeds.parse_paris(load("paris_information.json"),
                           load("paris_status.json"), NOW)
    both = df[df["mechanical"].notna() & df["ebike"].notna()]
    assert len(both) > 0
    # the published total is authoritative, but where the split is present it agrees
    consistent = both[both["mechanical"] + both["ebike"] == both["bikes"]]
    assert len(consistent) > 0


def test_paris_converts_epoch_last_reported():
    df = feeds.parse_paris(load("paris_information.json"),
                           load("paris_status.json"), NOW)
    assert str(df["last_reported"].dtype).startswith("datetime64")
    assert df["last_reported"].dt.tz is not None


def test_lyon_parses_to_the_common_schema():
    df = feeds.parse_lyon(load("lyon_information.json"),
                          load("lyon_status.json"), NOW)
    assert list(df.columns) == list(feeds.SNAPSHOT_COLUMNS)
    assert (df["city"] == "lyon").all()
    assert len(df) > 0


def test_lyon_carries_the_disabled_labels():
    df = feeds.parse_lyon(load("lyon_information.json"),
                          load("lyon_status.json"), NOW)
    assert df["disabled_bikes"].notna().any(), "Lyon is the labelled set"
    assert (df["disabled_bikes"].dropna() >= 0).all()


def test_lyon_maps_electrical_to_ebike():
    """Lyon says 'electrical', Paris says 'ebike'. One name downstream."""
    df = feeds.parse_lyon(load("lyon_information.json"),
                          load("lyon_status.json"), NOW)
    assert "ebike" in df.columns
    assert df["ebike"].notna().any()


def test_lyon_flattens_the_localised_name():
    """Lyon names arrive as [{'text':..,'language':..}], not a string."""
    df = feeds.parse_lyon(load("lyon_information.json"),
                          load("lyon_status.json"), NOW)
    assert df["station_name"].map(type).eq(str).all()
    assert df["station_name"].str.len().gt(0).any()


def test_lyon_parses_iso_last_reported():
    df = feeds.parse_lyon(load("lyon_information.json"),
                          load("lyon_status.json"), NOW)
    assert str(df["last_reported"].dtype).startswith("datetime64")
    assert df["last_reported"].dt.tz is not None


def test_absurd_last_reported_becomes_null():
    """One Paris station reports a sentinel timestamp ~2.9M minutes old."""
    status = load("paris_status.json")
    status["data"]["stations"][0]["last_reported"] = 0
    df = feeds.parse_paris(load("paris_information.json"), status, NOW)
    assert df["last_reported"].isna().any()


def test_station_missing_from_information_is_dropped():
    info = load("paris_information.json")
    dropped = info["data"]["stations"].pop(0)
    df = feeds.parse_paris(info, load("paris_status.json"), NOW)
    code = str(dropped.get("stationCode"))
    assert code not in set(df["station_id"])


def test_both_cities_are_registered():
    assert set(feeds.CITIES) == {"paris", "lyon"}
```

- [ ] **Step 3: Run the test to verify it fails**

Run: `cd velib-explorer && python3 -m pytest tests/test_feeds.py -q`
Expected: collection error, `ImportError: cannot import name 'feeds'`.

- [ ] **Step 4: Implement `feeds.py`**

```python
# velib-explorer/velib/feeds.py
"""
GBFS adapters. The only module that knows what the raw JSON looks like.

Paris and Lyon do not speak the same GBFS, and the differences matter:
Paris is v2-style with an epoch last_reported, a [{mechanical:n},{ebike:n}]
type split, and no disabled counts. Lyon is v3 with an ISO last_reported, a
[{vehicle_type_id,count}] split, localised names, and — the reason it is here —
num_vehicles_disabled, which is the ground truth the detector is scored against.
"""

import json
import ssl
import subprocess
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone

import pandas as pd
import pyarrow as pa

from velib import config

UA = "SUSI-student-project/1.0 (ESILV coursework)"
CA_BUNDLE = config.RAW_DIR / "cacert.pem"

SNAPSHOT_COLUMNS = (
    "ts", "city", "station_id", "station_name", "lat", "lon", "capacity",
    "mechanical", "ebike", "bikes", "docks_free",
    "disabled_bikes", "disabled_docks",
    "is_installed", "is_renting", "is_returning", "last_reported",
)

# A last_reported older than this is a sentinel, not a reading.
MAX_REPORT_AGE_DAYS = 30


def snapshot_schema():
    return pa.schema([
        ("ts", pa.timestamp("us", tz="UTC")),
        ("city", pa.string()),
        ("station_id", pa.string()),
        ("station_name", pa.string()),
        ("lat", pa.float64()),
        ("lon", pa.float64()),
        ("capacity", pa.int32()),
        ("mechanical", pa.int32()),
        ("ebike", pa.int32()),
        ("bikes", pa.int32()),
        ("docks_free", pa.int32()),
        ("disabled_bikes", pa.int32()),
        ("disabled_docks", pa.int32()),
        ("is_installed", pa.bool_()),
        ("is_renting", pa.bool_()),
        ("is_returning", pa.bool_()),
        ("last_reported", pa.timestamp("us", tz="UTC")),
    ])


_CTX = None


def _ssl_context():
    """Same approach as velib.elevation: use the exported macOS keychain bundle."""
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


def _default_opener(url, timeout=45):
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    return urllib.request.urlopen(request, timeout=timeout, context=_ssl_context())


def _get(url, opener=None):
    opener = opener or _default_opener
    with opener(url, timeout=45) as response:
        return json.loads(response.read().decode("utf-8"))


def _clean_reported(series, now):
    """Drop sentinel timestamps: a reading 30 days old is not a reading."""
    cutoff = pd.Timestamp(now) - pd.Timedelta(days=MAX_REPORT_AGE_DAYS)
    return series.where(series >= cutoff)


def _finish(frame, city, now):
    frame = frame.copy()
    frame["city"] = city
    frame["ts"] = pd.Timestamp(now)
    frame["station_id"] = frame["station_id"].astype(str)
    frame["station_name"] = frame["station_name"].fillna("").astype(str)
    for column in ("capacity", "mechanical", "ebike", "bikes", "docks_free",
                   "disabled_bikes", "disabled_docks"):
        frame[column] = frame[column].astype("Int32")
    for column in ("is_installed", "is_renting", "is_returning"):
        frame[column] = frame[column].fillna(False).astype(bool)
    frame["last_reported"] = _clean_reported(frame["last_reported"], now)
    return frame[list(SNAPSHOT_COLUMNS)]


def parse_paris(information, status, now):
    info = {}
    for station in information["data"]["stations"]:
        info[str(station["stationCode"])] = {
            "station_name": station.get("name"),
            "lat": station.get("lat"),
            "lon": station.get("lon"),
            "capacity": station.get("capacity"),
        }
    rows = []
    for station in status["data"]["stations"]:
        key = str(station["stationCode"])
        meta = info.get(key)
        if meta is None:          # in status but not information: unusable
            continue
        types = {}
        for entry in station.get("num_bikes_available_types") or []:
            types.update(entry)
        bikes = station.get("num_bikes_available")
        mechanical = types.get("mechanical")
        ebike = types.get("ebike")
        # The split is lost in some snapshots while the total survives; the total
        # wins and the split goes null rather than a misleading zero.
        if (mechanical or 0) + (ebike or 0) == 0 and (bikes or 0) > 0:
            mechanical = ebike = None
        rows.append({
            "station_id": key, **meta,
            "mechanical": mechanical, "ebike": ebike, "bikes": bikes,
            "docks_free": station.get("num_docks_available"),
            "disabled_bikes": None, "disabled_docks": None,   # Velib publishes none
            "is_installed": bool(station.get("is_installed")),
            "is_renting": bool(station.get("is_renting")),
            "is_returning": bool(station.get("is_returning")),
            "last_reported": pd.to_datetime(station.get("last_reported"),
                                            unit="s", utc=True, errors="coerce"),
        })
    return _finish(pd.DataFrame(rows), "paris", now)


def _lyon_name(value):
    """v3 names are [{'text':..,'language':..}]; prefer French, else the first."""
    if isinstance(value, str):
        return value
    if isinstance(value, list) and value:
        for entry in value:
            if entry.get("language", "").startswith("fr"):
                return entry.get("text", "")
        return value[0].get("text", "")
    return ""


def parse_lyon(information, status, now):
    info = {}
    for station in information["data"]["stations"]:
        info[str(station["station_id"])] = {
            "station_name": _lyon_name(station.get("name")),
            "lat": station.get("lat"),
            "lon": station.get("lon"),
            "capacity": station.get("capacity"),
        }
    rows = []
    for station in status["data"]["stations"]:
        key = str(station["station_id"])
        meta = info.get(key)
        if meta is None:
            continue
        types = {}
        for entry in station.get("vehicle_types_available") or []:
            types[entry.get("vehicle_type_id")] = entry.get("count")
        rows.append({
            "station_id": key, **meta,
            "mechanical": types.get("mechanical"),
            # Lyon says 'electrical'; one name downstream.
            "ebike": types.get("electrical", types.get("ebike")),
            "bikes": station.get("num_vehicles_available"),
            "docks_free": station.get("num_docks_available"),
            "disabled_bikes": station.get("num_vehicles_disabled"),
            "disabled_docks": station.get("num_docks_disabled"),
            "is_installed": bool(station.get("is_installed")),
            "is_renting": bool(station.get("is_renting")),
            "is_returning": bool(station.get("is_returning")),
            "last_reported": pd.to_datetime(station.get("last_reported"),
                                            utc=True, errors="coerce"),
        })
    return _finish(pd.DataFrame(rows), "lyon", now)


@dataclass(frozen=True)
class CityFeed:
    name: str
    information_url: str
    status_url: str
    parser: object
    has_labels: bool


CITIES = {
    "paris": CityFeed(
        "paris",
        "https://velib-metropole-opendata.smovengo.cloud/opendata/Velib_Metropole/station_information.json",
        "https://velib-metropole-opendata.smovengo.cloud/opendata/Velib_Metropole/station_status.json",
        parse_paris, False),
    "lyon": CityFeed(
        "lyon",
        "https://api.cyclocity.fr/contracts/lyon/gbfs/v3/station_information.json",
        "https://api.cyclocity.fr/contracts/lyon/gbfs/v3/station_status.json",
        parse_lyon, True),
}


def fetch_snapshot(city, now=None, opener=None):
    """Fetch both feeds for one city and return one snapshot frame."""
    feed = CITIES[city]
    now = now or datetime.now(timezone.utc)
    information = _get(feed.information_url, opener)
    status = _get(feed.status_url, opener)
    return feed.parser(information, status, now)
```

- [ ] **Step 5: Run the test to verify it passes**

Run: `cd velib-explorer && python3 -m pytest tests/test_feeds.py -q`
Expected: 12 passed.

- [ ] **Step 6: Verify against the live feeds**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -c "
import sys; sys.path.insert(0,'.')
from velib import feeds
for city in ('paris','lyon'):
    df = feeds.fetch_snapshot(city)
    gap = (df.capacity - df.bikes - df.docks_free)
    print(city, 'stations', len(df), '| docks', int(df.capacity.sum()),
          '| positive gap', int(gap[gap>0].sum()), '| negative gaps', int((gap<0).sum()))
    if city == 'lyon':
        labels = int(df.disabled_bikes.fillna(0).sum() + df.disabled_docks.fillna(0).sum())
        ratio = gap[gap>0].sum() / max(labels,1)
        print('   labelled disabled', labels, '| gap/label ratio %.2f' % ratio)
        assert 1.5 < ratio < 3.0, f'spec says about 2.0, got {ratio}'
print('OK')
"
```

Expected: Lyon ~465 stations, gap/label ratio between 1.5 and 3.0. This reproduces
the spec's central finding — the gap over-counts by about 2×.

- [ ] **Step 7: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git add velib-explorer/velib/feeds.py velib-explorer/tests/test_feeds.py velib-explorer/tests/fixtures
git commit -m "feat(detector): GBFS adapters for Paris and Lyon dialects

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>"
```

---

### Task 2: High-cadence poller, and start it running

This task ends by starting a long-running collector. Everything downstream needs
its output, so do this task before the analysis tasks even though the analysis is
more interesting.

**Files:**
- Create: `velib-explorer/velib/poller.py`
- Create: `velib-explorer/tests/test_poller.py`
- Create: `velib-explorer/run_poller.sh`
- Modify: `.gitignore` (add `velib-explorer/data/snapshots/`)

**Interfaces:**
- Consumes: `feeds.fetch_snapshot(city, now, opener)`, `feeds.snapshot_schema()`, `feeds.SNAPSHOT_COLUMNS`
- Produces:
  - `snapshot_path(city: str, day: date) -> pathlib.Path`
  - `append_snapshot(frame: pandas.DataFrame) -> pathlib.Path`
  - `poll_once(cities=("paris","lyon"), now=None, opener=None) -> dict[str, int]`
  - `load_snapshots(city: str, start=None, end=None) -> pandas.DataFrame`

- [ ] **Step 1: Write the failing test**

```python
# velib-explorer/tests/test_poller.py
from datetime import date, datetime, timezone

import pandas as pd
import pytest

from velib import feeds, poller


def frame(ts, city="lyon", ids=("1", "2")):
    rows = []
    for i in ids:
        rows.append({
            "ts": pd.Timestamp(ts), "city": city, "station_id": i,
            "station_name": f"S{i}", "lat": 45.7, "lon": 4.8,
            "capacity": 20, "mechanical": 5, "ebike": 2, "bikes": 7,
            "docks_free": 12, "disabled_bikes": 1, "disabled_docks": 0,
            "is_installed": True, "is_renting": True, "is_returning": True,
            "last_reported": pd.Timestamp(ts),
        })
    return pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))


def test_path_is_one_file_per_city_per_day(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    path = poller.snapshot_path("lyon", date(2026, 9, 29))
    assert path.parent.name == "lyon"
    assert path.name == "2026-09-29.parquet"


def test_append_creates_then_appends(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    t1 = datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 9, 29, 8, 2, tzinfo=timezone.utc)
    poller.append_snapshot(frame(t1))
    poller.append_snapshot(frame(t2))
    out = poller.load_snapshots("lyon")
    assert len(out) == 4
    assert out["ts"].nunique() == 2


def test_append_is_idempotent_for_a_repeated_timestamp(tmp_path, monkeypatch):
    """A restart inside the same minute must not double-count rows."""
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    t1 = datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc)
    poller.append_snapshot(frame(t1))
    poller.append_snapshot(frame(t1))
    out = poller.load_snapshots("lyon")
    assert len(out) == 2, "(ts, city, station_id) is the natural key"


def test_append_splits_across_days(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    poller.append_snapshot(frame(datetime(2026, 9, 29, 23, 59, tzinfo=timezone.utc)))
    poller.append_snapshot(frame(datetime(2026, 9, 30, 0, 1, tzinfo=timezone.utc)))
    assert poller.snapshot_path("lyon", date(2026, 9, 29)).is_file()
    assert poller.snapshot_path("lyon", date(2026, 9, 30)).is_file()
    assert len(poller.load_snapshots("lyon")) == 4


def test_load_filters_by_date(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    poller.append_snapshot(frame(datetime(2026, 9, 29, 12, 0, tzinfo=timezone.utc)))
    poller.append_snapshot(frame(datetime(2026, 9, 30, 12, 0, tzinfo=timezone.utc)))
    out = poller.load_snapshots("lyon", start=date(2026, 9, 30))
    assert out["ts"].dt.date.unique().tolist() == [date(2026, 9, 30)]


def test_load_missing_city_returns_empty_with_schema(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    out = poller.load_snapshots("paris")
    assert out.empty
    assert list(out.columns) == list(feeds.SNAPSHOT_COLUMNS)


def test_poll_once_writes_both_cities(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    calls = []

    def fake_fetch(city, now=None, opener=None):
        calls.append(city)
        return frame(now, city=city)

    monkeypatch.setattr(poller.feeds, "fetch_snapshot", fake_fetch)
    counts = poller.poll_once(now=datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc))
    assert counts == {"paris": 2, "lyon": 2}
    assert set(calls) == {"paris", "lyon"}


def test_poll_once_survives_one_city_failing(tmp_path, monkeypatch):
    """Lyon going down must not cost us the Paris snapshot."""
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)

    def fake_fetch(city, now=None, opener=None):
        if city == "lyon":
            raise RuntimeError("feed down")
        return frame(now, city=city)

    monkeypatch.setattr(poller.feeds, "fetch_snapshot", fake_fetch)
    counts = poller.poll_once(now=datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc))
    assert counts["paris"] == 2
    assert counts["lyon"] == 0
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd velib-explorer && python3 -m pytest tests/test_poller.py -q`
Expected: `ImportError: cannot import name 'poller'`.

- [ ] **Step 3: Implement `poller.py`**

```python
# velib-explorer/velib/poller.py
"""
High-cadence snapshot collector.

One Parquet file per city per UTC day. Rewriting a whole day on each append is
cheap at this size (a day is roughly 1,500 stations x 720 polls) and buys
crash-safety and idempotency for free: the natural key is (ts, city, station_id),
so a restart inside the same minute cannot double-count.
"""

import argparse
import time
from datetime import date, datetime, timezone

import pandas as pd

from velib import config, feeds

SNAPSHOT_DIR = config.DATA_DIR / "snapshots"
DEFAULT_INTERVAL_SECONDS = 120


def snapshot_path(city, day):
    return SNAPSHOT_DIR / city / f"{day.isoformat()}.parquet"


def append_snapshot(frame):
    """Append one poll's rows, de-duplicating on (ts, city, station_id)."""
    if frame.empty:
        return None
    written = None
    for day, part in frame.groupby(frame["ts"].dt.date):
        city = part["city"].iloc[0]
        path = snapshot_path(city, day)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file():
            part = pd.concat([pd.read_parquet(path), part], ignore_index=True)
        part = part.drop_duplicates(subset=["ts", "city", "station_id"], keep="last")
        part.to_parquet(path, index=False, compression="zstd")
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
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd velib-explorer && python3 -m pytest tests/test_poller.py -q`
Expected: 8 passed.

- [ ] **Step 5: Choose the interval from the measured feed cadence**

The cadence is already measured (see the spec's "Known data defects"): between
polls 60 s apart, **bike counts change for 165-319 of 1,519 Paris stations and
84-133 of 465 Lyon stations**, which matches the ~196 stations/minute implied by
Vélib's ~98 trips/minute. Both feeds carry real minute-resolution data.

Use **120 s**. That is fast enough to resolve individual rentals at all but the
busiest stations, and halves the storage against 60 s. Confirm the premise still
holds on your own collected data at Task 3 Step 5: if the share of `clean`
intervals showing any movement collapses, the feed has changed and the interval
needs revisiting.

Do **not** set the interval from `last_reported`; it is a heartbeat, not a
freshness marker.

- [ ] **Step 6: Write the runner and ignore the data**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
cat > run_poller.sh <<'EOF'
#!/usr/bin/env bash
# Polls Paris and Lyon every 2 minutes into data/snapshots/<city>/<date>.parquet.
# Stop with:  kill $(cat poller.pid)
cd "$(dirname "$0")"
echo $$ > poller.pid
exec python3 -m velib.poller --interval 120 >> poller.log 2>&1
EOF
chmod +x run_poller.sh
printf '\nvelib-explorer/data/snapshots/\nvelib-explorer/poller.log\nvelib-explorer/poller.pid\n' >> ../.gitignore
```

- [ ] **Step 7: Start the poller and confirm it writes**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
nohup ./run_poller.sh > /dev/null 2>&1 &
disown
sleep 150
tail -3 poller.log
python3 -c "
import sys; sys.path.insert(0,'.')
from velib import poller
for city in ('paris','lyon'):
    df = poller.load_snapshots(city)
    print(city, 'rows', len(df), 'polls', df.ts.nunique() if len(df) else 0)
"
```

Expected: at least 2 polls per city, Paris ~1,519 stations and Lyon ~465 per poll.

> **The poller must keep running from here to the end of the plan.** Tasks 5–8
> need days of history. Check it is alive at the start of each later task with
> `pgrep -f velib.poller`. If the Mac sleeps, the series gaps — that is survivable
> (gaps are handled) but reduces the sample.

- [ ] **Step 8: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git add velib-explorer/velib/poller.py velib-explorer/tests/test_poller.py velib-explorer/run_poller.sh .gitignore
git commit -m "feat(detector): two-city snapshot poller at 2-minute cadence

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>"
```

---

### Task 3: Rental inference from consecutive snapshots

**Files:**
- Create: `velib-explorer/velib/rentals.py`
- Create: `velib-explorer/tests/test_rentals.py`

**Interfaces:**
- Consumes: snapshot frames with `feeds.SNAPSHOT_COLUMNS`
- Produces:
  - `EVENT_COLUMNS: tuple[str, ...]` = `("station_id","city","t_start","t_end","minutes","rentals","returns","kind","bikes_start","mechanical_start","ebike_start")`
  - `infer_events(snapshots: pandas.DataFrame, require_fresh: bool = False) -> pandas.DataFrame`
  - `KIND_CLEAN = "clean"`, `KIND_AMBIGUOUS = "ambiguous"`, `KIND_STALE = "stale"`

- [ ] **Step 1: Write the failing test**

```python
# velib-explorer/tests/test_rentals.py
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from velib import feeds, rentals

T0 = datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc)


def snap(offset_min, bikes, docks, mech=None, ebike=None, reported=None,
         station="1", capacity=20, renting=True):
    ts = T0 + timedelta(minutes=offset_min)
    return {
        "ts": pd.Timestamp(ts), "city": "lyon", "station_id": station,
        "station_name": "S", "lat": 45.7, "lon": 4.8, "capacity": capacity,
        "mechanical": mech if mech is not None else bikes,
        "ebike": ebike if ebike is not None else 0,
        "bikes": bikes, "docks_free": docks,
        "disabled_bikes": 0, "disabled_docks": 0,
        "is_installed": True, "is_renting": renting, "is_returning": True,
        "last_reported": pd.Timestamp(ts if reported is None
                                      else T0 + timedelta(minutes=reported)),
    }


def frame(rows):
    return pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))


def test_a_departure_is_bikes_down_and_docks_up():
    events = rentals.infer_events(frame([snap(0, 7, 13), snap(2, 6, 14)]))
    assert len(events) == 1
    row = events.iloc[0]
    assert row["rentals"] == 1
    assert row["returns"] == 0
    assert row["kind"] == rentals.KIND_CLEAN
    assert row["minutes"] == pytest.approx(2.0)


def test_a_return_is_bikes_up_and_docks_down():
    events = rentals.infer_events(frame([snap(0, 7, 13), snap(2, 8, 12)]))
    assert events.iloc[0]["returns"] == 1
    assert events.iloc[0]["rentals"] == 0


def test_no_change_is_a_clean_interval_with_no_rentals():
    """This is the interval that matters: it is the evidence of staleness."""
    events = rentals.infer_events(frame([snap(0, 7, 13), snap(2, 7, 13)]))
    assert events.iloc[0]["kind"] == rentals.KIND_CLEAN
    assert events.iloc[0]["rentals"] == 0
    assert events.iloc[0]["bikes_start"] == 7


def test_a_van_drop_is_ambiguous_not_a_return():
    """Bikes and docks both moving the same way is not a user; exclude it."""
    events = rentals.infer_events(frame([snap(0, 7, 13), snap(2, 12, 13)]))
    assert events.iloc[0]["kind"] == rentals.KIND_AMBIGUOUS


def test_a_capacity_change_is_ambiguous():
    events = rentals.infer_events(
        frame([snap(0, 7, 13, capacity=20), snap(2, 7, 18, capacity=25)]))
    assert events.iloc[0]["kind"] == rentals.KIND_AMBIGUOUS


def test_unchanged_last_reported_is_still_clean_by_default():
    """
    last_reported is a hardware heartbeat, not a freshness marker. Measured over a
    12-minute probe: it advances for 0-3 stations per minute while bike counts
    change for 165-319. Treating an unmoved stamp as 'no data' would discard
    almost every interval, so the default must NOT gate on it.
    """
    events = rentals.infer_events(
        frame([snap(0, 7, 13, reported=0), snap(2, 7, 13, reported=0)]))
    assert events.iloc[0]["kind"] == rentals.KIND_CLEAN


def test_freshness_gating_is_available_but_opt_in():
    """Kept for a feed that genuinely freezes; never on by default."""
    events = rentals.infer_events(
        frame([snap(0, 7, 13, reported=0), snap(2, 7, 13, reported=0)]),
        require_fresh=True)
    assert events.iloc[0]["kind"] == rentals.KIND_STALE


def test_a_non_renting_station_is_ambiguous():
    events = rentals.infer_events(
        frame([snap(0, 7, 13), snap(2, 7, 13, renting=False)]))
    assert events.iloc[0]["kind"] == rentals.KIND_AMBIGUOUS


def test_multiple_stations_do_not_cross_contaminate():
    events = rentals.infer_events(frame([
        snap(0, 7, 13, station="1"), snap(0, 3, 17, station="2"),
        snap(2, 6, 14, station="1"), snap(2, 3, 17, station="2"),
    ]))
    by_station = events.set_index("station_id")
    assert by_station.loc["1", "rentals"] == 1
    assert by_station.loc["2", "rentals"] == 0


def test_a_long_gap_is_still_one_interval_with_its_real_duration():
    """The poller stopped for an hour. The interval is an hour, not two minutes."""
    events = rentals.infer_events(frame([snap(0, 7, 13), snap(60, 6, 14)]))
    assert events.iloc[0]["minutes"] == pytest.approx(60.0)


def test_single_snapshot_yields_no_events():
    assert rentals.infer_events(frame([snap(0, 7, 13)])).empty


def test_empty_input_returns_the_event_schema():
    out = rentals.infer_events(frame([]))
    assert list(out.columns) == list(rentals.EVENT_COLUMNS)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd velib-explorer && python3 -m pytest tests/test_rentals.py -q`
Expected: `ImportError: cannot import name 'rentals'`.

- [ ] **Step 3: Implement `rentals.py`**

```python
# velib-explorer/velib/rentals.py
"""
Turn consecutive station snapshots into rental events and exposure windows.

The inference is deliberately conservative. A user taking a bike moves bikes down
by one and docks up by one; anything else — a rebalancing van, a capacity change,
a dock going out of service, a station that stopped renting — is marked ambiguous
and contributes no exposure. Counting an ambiguous interval as 'no rental' would
manufacture exactly the evidence the detector looks for.

One thing this deliberately does NOT do: gate on last_reported. That field is a
per-station hardware heartbeat, not a data-freshness marker, and it lags badly —
measured over a 12-minute probe it advanced for 0-3 stations per minute while the
bike counts changed for 165-319 Paris and 84-133 Lyon stations. The availability
numbers are genuinely live at minute resolution; gating on the heartbeat would
throw nearly all of them away. require_fresh exists for a feed that truly
freezes, and defaults off.
"""

import pandas as pd

KIND_CLEAN = "clean"
KIND_AMBIGUOUS = "ambiguous"
KIND_STALE = "stale"

EVENT_COLUMNS = (
    "station_id", "city", "t_start", "t_end", "minutes",
    "rentals", "returns", "kind",
    "bikes_start", "mechanical_start", "ebike_start",
)


def infer_events(snapshots, require_fresh=False):
    """
    One row per consecutive pair of snapshots per station.

    require_fresh: when True, a pair whose last_reported did not advance is marked
    stale. Defaults OFF, because last_reported is a heartbeat rather than a
    freshness marker and turning this on discards nearly every usable interval.
    Turn it on only for a feed you have shown to be genuinely frozen.
    """
    if snapshots.empty:
        return pd.DataFrame(columns=list(EVENT_COLUMNS))

    frame = snapshots.sort_values(["station_id", "ts"]).copy()
    # station_id is unique only within a city: 225 ids are shared between
    # Paris and Lyon, so grouping on it alone would difference two different
    # stations and fabricate clean rental intervals.
    grouped = frame.groupby(["city", "station_id"], sort=False)

    previous = {column: grouped[column].shift(1) for column in
                ("ts", "bikes", "docks_free", "capacity", "mechanical", "ebike",
                 "last_reported", "is_renting")}

    out = pd.DataFrame({
        "station_id": frame["station_id"],
        "city": frame["city"],
        "t_start": previous["ts"],
        "t_end": frame["ts"],
        "bikes_start": previous["bikes"],
        "mechanical_start": previous["mechanical"],
        "ebike_start": previous["ebike"],
    })
    out["minutes"] = (out["t_end"] - out["t_start"]).dt.total_seconds() / 60.0

    delta_bikes = frame["bikes"] - previous["bikes"]
    delta_docks = frame["docks_free"] - previous["docks_free"]
    capacity_changed = frame["capacity"] != previous["capacity"]
    stopped_renting = ~(frame["is_renting"].astype(bool)
                        & previous["is_renting"].astype(bool))

    # A user swap conserves total docks: one fewer bike is one more free dock.
    conserved = (delta_bikes + delta_docks) == 0

    out["rentals"] = (-delta_bikes).clip(lower=0)
    out["returns"] = delta_bikes.clip(lower=0)

    kind = pd.Series(KIND_CLEAN, index=frame.index, dtype="object")
    kind = kind.mask(~conserved | capacity_changed | stopped_renting, KIND_AMBIGUOUS)
    if require_fresh:
        unchanged = frame["last_reported"] == previous["last_reported"]
        both_known = frame["last_reported"].notna() & previous["last_reported"].notna()
        kind = kind.mask(both_known & unchanged & (kind == KIND_CLEAN), KIND_STALE)
    out["kind"] = kind

    # An ambiguous interval teaches us nothing about demand.
    out.loc[out["kind"] != KIND_CLEAN, ["rentals", "returns"]] = 0

    out = out[out["t_start"].notna()]
    for column in ("rentals", "returns", "bikes_start", "mechanical_start",
                   "ebike_start"):
        out[column] = out[column].astype("Int32")
    return out[list(EVENT_COLUMNS)].reset_index(drop=True)
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd velib-explorer && python3 -m pytest tests/test_rentals.py -q`
Expected: 12 passed.

- [ ] **Step 5: Sanity-check against real collected data**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -c "
import sys; sys.path.insert(0,'.')
from velib import poller, rentals
for city in ('lyon','paris'):
    snaps = poller.load_snapshots(city)
    if snaps.empty: print(city,'no data yet'); continue
    ev = rentals.infer_events(snaps)
    total = len(ev)
    print(city, 'intervals', total)
    print('  ', ev.kind.value_counts().to_dict())
    clean = ev[ev.kind=='clean']
    if len(clean):
        print('   rentals seen', int(clean.rentals.sum()),
              '| exposure hours %.1f' % (clean.minutes.sum()/60))
"
```

Expect **both** cities to show a large majority of `clean` intervals and a real
rental count — the measured cadence says 165–319 Paris and 84–133 Lyon stations
change every minute, so at 120 s there is plenty of movement to find.

Two ways this can go wrong, and what each means:

- **Almost everything `stale`** — you left `require_fresh=True`. It must default
  off; `last_reported` is a heartbeat, not a freshness marker.
- **Almost everything `ambiguous`** — the conservation check is misfiring. Print
  a few offending pairs and look at whether `capacity` is fluctuating between
  polls, which would mean the station-information join is picking up a changing
  capacity and the check needs to tolerate it.

- [ ] **Step 6: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git add velib-explorer/velib/rentals.py velib-explorer/tests/test_rentals.py
git commit -m "feat(detector): infer rentals and exposure from snapshot pairs

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>"
```

---

### Task 4: Demand estimation with shrinkage

**Files:**
- Create: `velib-explorer/velib/demand.py`
- Create: `velib-explorer/tests/test_demand.py`

**Interfaces:**
- Consumes: `rentals.infer_events(...)` output, `rentals.KIND_CLEAN`
- Produces:
  - `estimate_rates(events, alpha: float = 5.0) -> pandas.DataFrame` with columns `("city","station_id","hour","rentals","exposure_hours","raw_rate","rate")`
  - `global_rate(events) -> float`
  - `rate_lookup(rates) -> dict[tuple[str,int], float]` — raises ValueError on a multi-city table

- [ ] **Step 1: Write the failing test**

```python
# velib-explorer/tests/test_demand.py
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from velib import demand, rentals

T0 = datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc)


def events(rows):
    """rows: (station, hour, minutes, rentals, bikes_start, kind)"""
    recs = []
    for station, hour, minutes, n, bikes, kind in rows:
        start = T0.replace(hour=hour)
        recs.append({
            "station_id": station, "city": "lyon",
            "t_start": pd.Timestamp(start),
            "t_end": pd.Timestamp(start + timedelta(minutes=minutes)),
            "minutes": float(minutes), "rentals": n, "returns": 0, "kind": kind,
            "bikes_start": bikes, "mechanical_start": bikes, "ebike_start": 0,
        })
    return pd.DataFrame(recs, columns=list(rentals.EVENT_COLUMNS))


def test_rate_is_rentals_per_hour_of_exposure():
    # 2 rentals over 60 minutes at station A hour 8 -> 2/hour
    rows = [("A", 8, 30, 1, 5, "clean"), ("A", 8, 30, 1, 5, "clean")]
    rates = demand.estimate_rates(events(rows), alpha=0.0)
    row = rates.set_index(["station_id", "hour"]).loc[("A", 8)]
    assert row["exposure_hours"] == pytest.approx(1.0)
    assert row["raw_rate"] == pytest.approx(2.0)


def test_exposure_excludes_intervals_with_no_bikes():
    """
    You cannot rent from an empty station, so an empty interval is not evidence
    of low demand. Counting it censors the rate downward exactly at the stations
    that run dry, which are the ones the detector cares about.
    """
    rows = [("A", 8, 60, 1, 5, "clean"), ("A", 8, 60, 0, 0, "clean")]
    rates = demand.estimate_rates(events(rows), alpha=0.0)
    row = rates.set_index(["station_id", "hour"]).loc[("A", 8)]
    assert row["exposure_hours"] == pytest.approx(1.0), "the empty hour is not exposure"
    assert row["raw_rate"] == pytest.approx(1.0)


def test_exposure_excludes_ambiguous_intervals():
    rows = [("A", 8, 60, 1, 5, "clean"), ("A", 8, 60, 0, 5, "ambiguous")]
    rates = demand.estimate_rates(events(rows), alpha=0.0)
    assert rates.set_index(["station_id", "hour"]).loc[("A", 8), "exposure_hours"] \
        == pytest.approx(1.0)


def test_exposure_excludes_stale_intervals():
    rows = [("A", 8, 60, 1, 5, "clean"), ("A", 8, 60, 0, 5, "stale")]
    rates = demand.estimate_rates(events(rows), alpha=0.0)
    assert rates.set_index(["station_id", "hour"]).loc[("A", 8), "exposure_hours"] \
        == pytest.approx(1.0)


def test_shrinkage_pulls_a_thin_estimate_toward_the_network_mean():
    """
    One rental in six minutes is 10/hour raw, which is noise, not demand.
    With shrinkage it must land far below the raw value.
    """
    rows = [("Busy", 8, 60, 10, 5, "clean")] * 10 + [("Thin", 8, 6, 1, 5, "clean")]
    rates = demand.estimate_rates(events(rows), alpha=5.0).set_index(
        ["station_id", "hour"])
    thin = rates.loc[("Thin", 8)]
    assert thin["raw_rate"] == pytest.approx(10.0)
    assert thin["rate"] < 10.0
    busy = rates.loc[("Busy", 8)]
    assert abs(busy["rate"] - busy["raw_rate"]) < abs(thin["rate"] - thin["raw_rate"]), \
        "a well-observed station should barely move"


def test_alpha_zero_disables_shrinkage():
    rows = [("A", 8, 6, 1, 5, "clean")]
    rates = demand.estimate_rates(events(rows), alpha=0.0)
    assert rates.iloc[0]["rate"] == pytest.approx(rates.iloc[0]["raw_rate"])


def test_hours_are_kept_separate():
    rows = [("A", 8, 60, 6, 5, "clean"), ("A", 3, 60, 0, 5, "clean")]
    rates = demand.estimate_rates(events(rows), alpha=0.0).set_index(
        ["station_id", "hour"])
    assert rates.loc[("A", 8), "raw_rate"] == pytest.approx(6.0)
    assert rates.loc[("A", 3), "raw_rate"] == pytest.approx(0.0)


def test_global_rate_is_total_rentals_over_total_exposure():
    rows = [("A", 8, 60, 2, 5, "clean"), ("B", 8, 60, 4, 5, "clean")]
    assert demand.global_rate(events(rows)) == pytest.approx(3.0)


def test_global_rate_of_nothing_is_zero_not_nan():
    assert demand.global_rate(events([])) == 0.0


def test_lookup_returns_a_usable_default_for_unseen_station_hours():
    rows = [("A", 8, 60, 2, 5, "clean")]
    lookup = demand.rate_lookup(demand.estimate_rates(events(rows)))
    assert ("A", 8) in lookup
    assert lookup.get(("Z", 4), 0.0) == 0.0
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd velib-explorer && python3 -m pytest tests/test_demand.py -q`
Expected: `ImportError: cannot import name 'demand'`.

- [ ] **Step 3: Implement `demand.py`**

```python
# velib-explorer/velib/demand.py
"""
Per-station, per-hour rental rates.

Two things make this harder than counting:

Censoring. You cannot observe a rental at a station with no bikes, so intervals
with an empty station are not evidence of low demand and must not count as
exposure. Ignoring this biases the rate downward exactly at the stations that run
dry — which are the ones the detector is trying to reason about.

Thin data. A week of two-minute polling still leaves most station-hours with a
handful of events, where one rental in six minutes reads as 10 per hour. Rates
are shrunk toward the network mean with a Gamma-Poisson prior: alpha is the
strength of that prior in units of hours of exposure.
"""

import pandas as pd

from velib import rentals

DEFAULT_ALPHA = 5.0


def _usable(events):
    """Clean intervals during which the station actually had a bike to rent."""
    if events.empty:
        return events
    return events[(events["kind"] == rentals.KIND_CLEAN)
                  & (events["bikes_start"].fillna(0) > 0)]


def global_rate(events):
    """Network-wide rentals per hour of usable exposure."""
    usable = _usable(events)
    if usable.empty:
        return 0.0
    hours = usable["minutes"].sum() / 60.0
    if hours <= 0:
        return 0.0
    return float(usable["rentals"].sum()) / hours


def estimate_rates(events, alpha=DEFAULT_ALPHA):
    """
    Rentals per hour for each (station, hour-of-day).

    alpha is the prior weight in hours: the posterior mean is
    (rentals + alpha * global) / (exposure_hours + alpha), so a station-hour with
    far less than alpha hours of exposure is dominated by the network mean, and
    one with far more is dominated by its own data.
    """
    columns = ["city", "station_id", "hour", "rentals", "exposure_hours",
               "raw_rate", "rate"]
    usable = _usable(events)
    if usable.empty:
        return pd.DataFrame(columns=columns)

    working = usable.assign(hour=usable["t_start"].dt.hour)
    # station_id is unique only within a city: 225 ids collide between Paris
    # and Lyon, so grouping on it alone would merge two different stations.
    grouped = working.groupby(["city", "station_id", "hour"], as_index=False).agg(
        rentals=("rentals", "sum"),
        minutes=("minutes", "sum"),
    )
    grouped["exposure_hours"] = grouped["minutes"] / 60.0
    grouped["raw_rate"] = grouped["rentals"] / grouped["exposure_hours"].replace(0, pd.NA)
    grouped["raw_rate"] = grouped["raw_rate"].fillna(0.0).astype(float)

    mean_rate = global_rate(events)
    if alpha > 0:
        grouped["rate"] = ((grouped["rentals"] + alpha * mean_rate)
                           / (grouped["exposure_hours"] + alpha))
    else:
        grouped["rate"] = grouped["raw_rate"]
    grouped["rate"] = grouped["rate"].astype(float)
    return grouped[columns]


def rate_lookup(rates):
    """
    {(station_id, hour): rate} for the scorer.

    Single-city by contract. station_id is unique only within a city (225 ids are
    shared between Paris and Lyon), so a two-city table would silently collapse
    two different stations onto one key. Raise rather than return a wrong answer.
    """
    if rates.empty:
        return {}
    cities = set(rates["city"].unique())
    if len(cities) > 1:
        raise ValueError(
            f"rate_lookup needs one city at a time, got {sorted(cities)}; "
            "station ids are not unique across cities")
    return {(row.station_id, int(row.hour)): float(row.rate)
            for row in rates.itertuples()}
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd velib-explorer && python3 -m pytest tests/test_demand.py -q`
Expected: 10 passed.

- [ ] **Step 5: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git add velib-explorer/velib/demand.py velib-explorer/tests/test_demand.py
git commit -m "feat(detector): per-station hourly demand with shrinkage

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>"
```

---

### Task 5: The detector — staleness, gap, and the blended ranking

**Files:**
- Create: `velib-explorer/velib/detect.py`
- Create: `velib-explorer/tests/test_detect.py`

**Interfaces:**
- Consumes: `demand.rate_lookup(...)`, `rentals.infer_events(...)`, snapshot frames
- Produces:
  - `staleness_score(minutes_idle: float, station_id: str, hour: int, rates: dict) -> float`
  - `spells(events) -> pandas.DataFrame` with `("station_id","city","t_end","idle_minutes","bikes_start")`
  - `dock_gap(snapshots) -> pandas.Series`
  - `rank_stations(snapshots, events, rates, weight_gap=0.5, min_bikes=1) -> pandas.DataFrame`
  - Ranking columns: `("station_id","city","station_name","lat","lon","bikes","capacity","gap","idle_minutes","staleness","gap_score","score","suspect_bikes","flags")`

- [ ] **Step 1: Write the failing test**

```python
# velib-explorer/tests/test_detect.py
import math
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from velib import detect, feeds, rentals

T0 = datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc)


def snap(offset_min, bikes, docks, capacity=20, station="1",
         disabled=None, renting=True, reported_offset=None):
    ts = T0 + timedelta(minutes=offset_min)
    reported = ts if reported_offset is None else T0 + timedelta(minutes=reported_offset)
    return {
        "ts": pd.Timestamp(ts), "city": "lyon", "station_id": station,
        "station_name": f"S{station}", "lat": 45.7, "lon": 4.8,
        "capacity": capacity, "mechanical": bikes, "ebike": 0, "bikes": bikes,
        "docks_free": docks, "disabled_bikes": disabled, "disabled_docks": None,
        "is_installed": True, "is_renting": renting, "is_returning": True,
        "last_reported": pd.Timestamp(reported),
    }


def frame(rows):
    return pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))


def test_staleness_rises_with_idle_time():
    rates = {("1", 8): 6.0}    # 6 rentals/hour = one every 10 minutes
    low = detect.staleness_score(5, "1", 8, rates)
    high = detect.staleness_score(120, "1", 8, rates)
    assert 0 <= low < high <= 1


def test_staleness_matches_the_poisson_formula():
    """1 - exp(-mu * t). At 6/hour for 60 minutes: 1 - e^-6."""
    rates = {("1", 8): 6.0}
    assert detect.staleness_score(60, "1", 8, rates) == pytest.approx(1 - math.exp(-6))


def test_staleness_is_zero_where_there_is_no_demand():
    """A station nobody uses is not suspicious just because nobody used it."""
    assert detect.staleness_score(600, "1", 3, {("1", 3): 0.0}) == 0.0
    assert detect.staleness_score(600, "unknown", 8, {}) == 0.0


def test_dock_gap_is_capacity_minus_bikes_minus_free_docks():
    gaps = detect.dock_gap(frame([snap(0, 7, 10, capacity=20)]))
    assert gaps.iloc[0] == 3


def test_negative_gap_is_preserved_for_flagging_not_clipped():
    gaps = detect.dock_gap(frame([snap(0, 15, 10, capacity=20)]))
    assert gaps.iloc[0] == -5


def test_spells_measure_time_since_the_last_rental():
    events = rentals.infer_events(frame([
        snap(0, 7, 13), snap(10, 6, 14),      # rental at t=10
        snap(20, 6, 14), snap(30, 6, 14),     # idle since
    ]))
    out = detect.spells(events).set_index("station_id")
    assert out.loc["1", "idle_minutes"] == pytest.approx(20.0)


def test_a_station_that_just_rented_has_no_spell():
    events = rentals.infer_events(frame([snap(0, 7, 13), snap(10, 6, 14)]))
    out = detect.spells(events).set_index("station_id")
    assert out.loc["1", "idle_minutes"] == pytest.approx(0.0)


def test_ranking_puts_the_idle_busy_station_above_the_quiet_one():
    rows = []
    for m in range(0, 61, 10):
        rows.append(snap(m, 7, 13, station="busy_idle"))   # never rents
        rows.append(snap(m, 7, 13, station="quiet"))       # also never rents
    snaps = frame(rows)
    events = rentals.infer_events(snaps)
    rates = {("busy_idle", 8): 12.0, ("quiet", 8): 0.05}
    ranked = detect.rank_stations(snaps, events, rates)
    assert ranked.iloc[0]["station_id"] == "busy_idle"


def test_ranking_never_reads_the_disabled_labels():
    """
    The labels are the test set. If the scorer touches them the whole validation
    is meaningless, so prove the ranking is identical with them removed.
    """
    rows = []
    for m in range(0, 61, 10):
        rows.append(snap(m, 7, 13, station="a", disabled=9))
        rows.append(snap(m, 5, 15, station="b", disabled=0))
    snaps = frame(rows)
    events = rentals.infer_events(snaps)
    rates = {("a", 8): 6.0, ("b", 8): 6.0}
    with_labels = detect.rank_stations(snaps, events, rates)

    blinded = snaps.copy()
    blinded["disabled_bikes"] = pd.NA
    blinded["disabled_docks"] = pd.NA
    without = detect.rank_stations(blinded, events, rates)

    pd.testing.assert_frame_equal(
        with_labels.drop(columns=["flags"]).reset_index(drop=True),
        without.drop(columns=["flags"]).reset_index(drop=True))


def test_stations_below_min_bikes_are_excluded():
    """An empty station cannot be hiding a broken bike."""
    rows = [snap(m, 0, 20, station="empty") for m in range(0, 61, 10)]
    snaps = frame(rows)
    ranked = detect.rank_stations(snaps, rentals.infer_events(snaps),
                                  {("empty", 8): 6.0}, min_bikes=1)
    assert "empty" not in set(ranked["station_id"])


def test_weight_shifts_the_ranking_between_the_two_signals():
    rows = []
    for m in range(0, 61, 10):
        # gap_only: big dock gap, but nobody wants a bike here
        rows.append(snap(m, 4, 6, capacity=20, station="gap_only"))
        # stale_only: no gap at all, but busy and idle
        rows.append(snap(m, 8, 12, capacity=20, station="stale_only"))
    snaps = frame(rows)
    events = rentals.infer_events(snaps)
    rates = {("gap_only", 8): 0.01, ("stale_only", 8): 12.0}
    gap_heavy = detect.rank_stations(snaps, events, rates, weight_gap=1.0)
    stale_heavy = detect.rank_stations(snaps, events, rates, weight_gap=0.0)
    assert gap_heavy.iloc[0]["station_id"] == "gap_only"
    assert stale_heavy.iloc[0]["station_id"] == "stale_only"


def test_negative_gap_is_flagged_as_a_data_error():
    rows = [snap(m, 15, 10, capacity=20, station="bad") for m in range(0, 31, 10)]
    snaps = frame(rows)
    ranked = detect.rank_stations(snaps, rentals.infer_events(snaps),
                                  {("bad", 8): 6.0})
    assert "negative_gap" in ranked.set_index("station_id").loc["bad", "flags"]


def test_empty_input_returns_the_ranking_schema():
    out = detect.rank_stations(frame([]), rentals.infer_events(frame([])), {})
    assert list(out.columns) == list(detect.RANKING_COLUMNS)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd velib-explorer && python3 -m pytest tests/test_detect.py -q`
Expected: `ImportError: cannot import name 'detect'`.

- [ ] **Step 3: Implement `detect.py`**

```python
# velib-explorer/velib/detect.py
"""
The detector: two signals, blended into one ranking.

Signal A, the dock gap, is capacity minus bikes minus free docks — docks holding
something unrentable, or broken themselves. Measured on Lyon it over-counts real
disabled equipment by about 2x, because it cannot tell a broken bike from a
broken dock.

Signal B, Kaspi staleness, is the probability that at least one would-be renter
arrived during a no-rental spell: 1 - exp(-mu * t). It cannot tell a broken bike
from a station nobody visits, which is why it is multiplied by demand rather than
used alone.

NOTHING IN THIS MODULE MAY READ disabled_bikes OR disabled_docks. Those are the
test set. test_ranking_never_reads_the_disabled_labels enforces it.
"""

import math

import pandas as pd

RANKING_COLUMNS = (
    "station_id", "city", "station_name", "lat", "lon", "bikes", "capacity",
    "gap", "idle_minutes", "staleness", "gap_score", "score", "suspect_bikes",
    "flags",
)

DEFAULT_WEIGHT_GAP = 0.5
DEFAULT_MIN_BIKES = 1
# Beyond this the gap score saturates: 6 dead docks is not twice as urgent as 3.
GAP_SATURATION = 6.0


def staleness_score(minutes_idle, station_id, hour, rates):
    """
    P(at least one renter arrived during the spell) = 1 - exp(-mu * t).

    Uses the rate for the hour the spell ends in. A spell crossing several hours
    is approximated by that single rate; with spells usually under a couple of
    hours the error is small next to the noise in mu itself.
    """
    rate = rates.get((station_id, int(hour)), 0.0)
    if rate <= 0 or minutes_idle <= 0:
        return 0.0
    return 1.0 - math.exp(-rate * (minutes_idle / 60.0))


def dock_gap(snapshots):
    """capacity - bikes - docks_free. Negative values are preserved for flagging."""
    if snapshots.empty:
        return pd.Series(dtype="Int32")
    return (snapshots["capacity"].astype("Int32")
            - snapshots["bikes"].astype("Int32")
            - snapshots["docks_free"].astype("Int32"))


def spells(events):
    """Minutes since each station's last observed rental, as of its last snapshot."""
    columns = ["station_id", "city", "t_end", "idle_minutes", "bikes_start"]
    if events.empty:
        return pd.DataFrame(columns=columns)

    rows = []
    for (_, station_id), group in events.sort_values("t_end").groupby(
            ["city", "station_id"]):
        latest = group.iloc[-1]
        rented = group[group["rentals"].fillna(0) > 0]
        if rented.empty:
            # never seen renting in the window: idle for the whole observed span
            idle = (latest["t_end"] - group.iloc[0]["t_start"]).total_seconds() / 60.0
        else:
            idle = (latest["t_end"] - rented.iloc[-1]["t_end"]).total_seconds() / 60.0
        rows.append({
            "station_id": station_id, "city": latest["city"],
            "t_end": latest["t_end"], "idle_minutes": float(max(idle, 0.0)),
            "bikes_start": latest["bikes_start"],
        })
    return pd.DataFrame(rows, columns=columns)


def rank_stations(snapshots, events, rates, weight_gap=DEFAULT_WEIGHT_GAP,
                  min_bikes=DEFAULT_MIN_BIKES, gap_saturation=GAP_SATURATION):
    """
    One row per station, worst first.

    score = (weight_gap * gap_score + (1 - weight_gap) * staleness) * suspect_bikes
    """
    if snapshots.empty:
        return pd.DataFrame(columns=list(RANKING_COLUMNS))

    # drop_duplicates, not groupby().last(): GroupBy.last() takes the last
    # non-null value per column independently, so it can assemble a row from
    # several timestamps. This takes the whole latest row.
    latest = (snapshots.sort_values("ts")
              .drop_duplicates(subset=["city", "station_id"], keep="last")
              .reset_index(drop=True))
    latest["gap"] = dock_gap(latest)

    idle = spells(events).set_index("station_id")["idle_minutes"]
    latest["idle_minutes"] = latest["station_id"].map(idle).fillna(0.0)

    hours = latest["ts"].dt.hour
    latest["staleness"] = [
        staleness_score(m, s, h, rates)
        for m, s, h in zip(latest["idle_minutes"], latest["station_id"], hours)
    ]

    gap_positive = latest["gap"].astype("Float64").fillna(0).clip(lower=0)
    latest["gap_score"] = (gap_positive / gap_saturation).clip(upper=1.0).astype(float)

    # How many bikes could plausibly be the broken ones.
    latest["suspect_bikes"] = (latest["bikes"].astype("Float64").fillna(0)
                               + gap_positive).astype(float)

    blended = (weight_gap * latest["gap_score"]
               + (1.0 - weight_gap) * latest["staleness"])
    latest["score"] = (blended * latest["suspect_bikes"]).astype(float)

    flags = []
    for row in latest.itertuples():
        marks = []
        if pd.notna(row.gap) and row.gap < 0:
            marks.append("negative_gap")
        if not bool(row.is_renting):
            marks.append("not_renting")
        if pd.isna(row.last_reported):
            marks.append("no_last_reported")
        else:
            age = (row.ts - row.last_reported).total_seconds() / 60.0
            if age > 60:
                marks.append("stale_feed")
        flags.append(",".join(marks))
    latest["flags"] = flags

    ranked = latest[latest["bikes"].astype("Float64").fillna(0) >= min_bikes]
    ranked = ranked.sort_values("score", ascending=False)
    return ranked[list(RANKING_COLUMNS)].reset_index(drop=True)
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd velib-explorer && python3 -m pytest tests/test_detect.py -q`
Expected: 13 passed. The label-leak test is the important one.

- [ ] **Step 5: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git add velib-explorer/velib/detect.py velib-explorer/tests/test_detect.py
git commit -m "feat(detector): blend dock gap with Kaspi staleness into a ranking

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>"
```

---

### Task 6: Validation against Lyon, with honest baselines

This is the task that decides whether the idea survives. It must be possible for
it to fail.

**Files:**
- Create: `velib-explorer/velib/validate.py`
- Create: `velib-explorer/tests/test_validate.py`

**Interfaces:**
- Consumes: `detect.rank_stations(...)` output, Lyon snapshots with labels
- Produces:
  - `label_stations(snapshots) -> pandas.DataFrame` with `("station_id","has_disabled","disabled_bikes")`
  - `precision_at_k(ranked, labels, k: int = 20) -> float`
  - `baseline_random(labels, k: int = 20, seed: int = 0, trials: int = 200) -> float`
  - `evaluate(snapshots, events, rates, k: int = 20, **kwargs) -> pandas.DataFrame` with columns `("method","precision_at_k","lift_over_random")`

- [ ] **Step 1: Write the failing test**

```python
# velib-explorer/tests/test_validate.py
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from velib import detect, feeds, rentals, validate

T0 = datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc)


def snap(offset_min, station, bikes=7, docks=13, capacity=20, disabled=0):
    ts = T0 + timedelta(minutes=offset_min)
    return {
        "ts": pd.Timestamp(ts), "city": "lyon", "station_id": station,
        "station_name": f"S{station}", "lat": 45.7, "lon": 4.8,
        "capacity": capacity, "mechanical": bikes, "ebike": 0, "bikes": bikes,
        "docks_free": docks, "disabled_bikes": disabled, "disabled_docks": 0,
        "is_installed": True, "is_renting": True, "is_returning": True,
        "last_reported": pd.Timestamp(ts),
    }


def frame(rows):
    return pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))


def test_labels_mark_stations_with_a_disabled_vehicle():
    snaps = frame([snap(0, "a", disabled=2), snap(0, "b", disabled=0)])
    labels = validate.label_stations(snaps).set_index("station_id")
    assert bool(labels.loc["a", "has_disabled"]) is True
    assert bool(labels.loc["b", "has_disabled"]) is False


def test_labels_use_the_latest_snapshot_per_station():
    snaps = frame([snap(0, "a", disabled=0), snap(10, "a", disabled=3)])
    labels = validate.label_stations(snaps).set_index("station_id")
    assert labels.loc["a", "disabled_bikes"] == 3


def test_precision_at_k_counts_hits_in_the_top_k():
    ranked = pd.DataFrame({"station_id": ["a", "b", "c", "d"]})
    labels = pd.DataFrame({"station_id": list("abcd"),
                           "has_disabled": [True, False, True, False]})
    assert validate.precision_at_k(ranked, labels, k=2) == pytest.approx(0.5)
    assert validate.precision_at_k(ranked, labels, k=4) == pytest.approx(0.5)


def test_precision_at_k_handles_k_larger_than_the_ranking():
    ranked = pd.DataFrame({"station_id": ["a"]})
    labels = pd.DataFrame({"station_id": ["a", "b"], "has_disabled": [True, False]})
    assert validate.precision_at_k(ranked, labels, k=10) == pytest.approx(1.0)


def test_precision_of_an_empty_ranking_is_nan():
    import math
    labels = pd.DataFrame({"station_id": ["a"], "has_disabled": [True]})
    assert math.isnan(validate.precision_at_k(pd.DataFrame({"station_id": []}),
                                              labels, k=5))


def test_random_baseline_approximates_the_base_rate():
    """
    The base rate is the number that can quietly kill this idea: on live Lyon,
    ~45% of stations have a disabled vehicle, so random precision@20 is ~0.45 and
    a detector scoring 0.5 has demonstrated nothing.
    """
    labels = pd.DataFrame({
        "station_id": [str(i) for i in range(100)],
        "has_disabled": [i < 45 for i in range(100)],
    })
    assert validate.baseline_random(labels, k=20, trials=500) == pytest.approx(0.45, abs=0.06)


def test_evaluate_reports_every_baseline():
    rows = []
    for m in range(0, 61, 10):
        rows.append(snap(m, "hit", bikes=7, docks=10, disabled=3))
        rows.append(snap(m, "miss", bikes=7, docks=13, disabled=0))
    snaps = frame(rows)
    events = rentals.infer_events(snaps)
    rates = {("hit", 8): 6.0, ("miss", 8): 6.0}
    table = validate.evaluate(snaps, events, rates, k=1)
    methods = set(table["method"])
    assert {"combined", "gap only", "staleness only", "random"} <= methods
    assert "lift_over_random" in table.columns


def test_evaluate_lift_is_relative_to_the_random_row():
    rows = []
    for m in range(0, 61, 10):
        rows.append(snap(m, "hit", bikes=7, docks=10, disabled=3))
        rows.append(snap(m, "miss", bikes=7, docks=13, disabled=0))
    snaps = frame(rows)
    table = validate.evaluate(snaps, rentals.infer_events(snaps),
                              {("hit", 8): 6.0, ("miss", 8): 6.0}, k=1)
    random_row = table[table["method"] == "random"].iloc[0]
    assert random_row["lift_over_random"] == pytest.approx(1.0)
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd velib-explorer && python3 -m pytest tests/test_validate.py -q`
Expected: `ImportError: cannot import name 'validate'`.

- [ ] **Step 3: Implement `validate.py`**

```python
# velib-explorer/velib/validate.py
"""
Score the detector against Lyon's published labels.

This is the only module permitted to read disabled_bikes / disabled_docks.

The bar is deliberately unkind. On live Lyon roughly 45% of stations have at
least one disabled vehicle, so picking 20 stations at random already scores about
0.45. A combined score of 0.5 is noise dressed as a result. Report the random
baseline next to every number so that cannot be glossed over.
"""

import numpy as np
import pandas as pd

from velib import detect


def label_stations(snapshots):
    """Ground truth per station, from its most recent snapshot."""
    columns = ["station_id", "has_disabled", "disabled_bikes"]
    if snapshots.empty:
        return pd.DataFrame(columns=columns)
    latest = (snapshots.sort_values("ts")
              .drop_duplicates(subset=["city", "station_id"], keep="last")
              .reset_index(drop=True))
    out = pd.DataFrame({
        "station_id": latest["station_id"],
        "disabled_bikes": latest["disabled_bikes"].fillna(0).astype(int),
    })
    out["has_disabled"] = out["disabled_bikes"] > 0
    return out[columns]


def precision_at_k(ranked, labels, k=20):
    """Share of the top k ranked stations that really have a disabled vehicle."""
    if ranked.empty:
        return float("nan")
    truth = dict(zip(labels["station_id"], labels["has_disabled"]))
    top = ranked["station_id"].head(k).tolist()
    if not top:
        return float("nan")
    return sum(bool(truth.get(s, False)) for s in top) / len(top)


def baseline_random(labels, k=20, seed=0, trials=200):
    """Expected precision@k from picking k stations at random."""
    if labels.empty:
        return float("nan")
    values = labels["has_disabled"].to_numpy(dtype=bool)
    if len(values) == 0:
        return float("nan")
    size = min(k, len(values))
    rng = np.random.default_rng(seed)
    return float(np.mean([
        values[rng.choice(len(values), size=size, replace=False)].mean()
        for _ in range(trials)
    ]))


def evaluate(snapshots, events, rates, k=20, **kwargs):
    """Compare the combined detector with each single signal and with random."""
    labels = label_stations(snapshots)

    combined = detect.rank_stations(snapshots, events, rates,
                                    weight_gap=kwargs.pop("weight_gap", 0.5),
                                    **kwargs)

    # The single-signal baselines rank on the raw component columns rather than
    # on rank_stations(weight_gap=1.0 / 0.0). Those would not isolate anything:
    # score = blended * suspect_bikes, and suspect_bikes = bikes + gap_positive,
    # so gap magnitude leaks into the staleness-only ranking (measured
    # corr(gap_positive, suspect_bikes) = 0.27 on live Lyon data). A baseline
    # secretly carrying the other signal inflates itself and compresses the very
    # difference this comparison exists to measure.
    gap_only = combined.sort_values("gap_score", ascending=False)
    stale_only = combined.sort_values("staleness", ascending=False)

    random_precision = baseline_random(labels, k=k)
    rows = [
        ("combined", precision_at_k(combined, labels, k)),
        ("gap only", precision_at_k(gap_only, labels, k)),
        ("staleness only", precision_at_k(stale_only, labels, k)),
        ("random", random_precision),
    ]
    table = pd.DataFrame(rows, columns=["method", "precision_at_k"])
    table["lift_over_random"] = table["precision_at_k"] / random_precision \
        if random_precision else float("nan")
    return table
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd velib-explorer && python3 -m pytest tests/test_validate.py -q`
Expected: 8 passed.

- [ ] **Step 5: Run the real evaluation on collected Lyon data**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -c "
import sys; sys.path.insert(0,'.')
from velib import poller, rentals, demand, validate
snaps = poller.load_snapshots('lyon')
print('Lyon rows', len(snaps), '| polls', snaps.ts.nunique(),
      '| span', snaps.ts.min(), '->', snaps.ts.max())
events = rentals.infer_events(snaps)
rates = demand.rate_lookup(demand.estimate_rates(events))
labels = validate.label_stations(snaps)
print('base rate: %.1f%% of %d stations have a disabled vehicle'
      % (100*labels.has_disabled.mean(), len(labels)))
print()
print(validate.evaluate(snaps, events, rates, k=20).round(3).to_string(index=False))
"
```

**Record the output verbatim in `docs/validation-log.md`, including the date and
how many hours of data it rests on.** Re-run it as data accumulates; precision on
one day of data is not evidence.

**Interpretation, decided in advance so the result cannot be rationalised after
the fact:**
- `combined` lift over random **below 1.2** → the detector is not working. Say so.
  The MFP finding becomes "the dock gap over-counts by 2x and the public feed is
  too coarse to fix it", which is a real, defensible, negative result.
- lift **1.2–1.5** → promising, needs more data before any claim.
- lift **above 1.5**, and combined beating both single signals → the pitch stands.

- [ ] **Step 6: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git add velib-explorer/velib/validate.py velib-explorer/tests/test_validate.py docs/validation-log.md
git commit -m "feat(detector): Lyon validation with random and single-signal baselines

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>"
```

---

### Task 7: The morning-round page

**Files:**
- Create: `velib-explorer/pages/6_Broken_bikes.py`
- Modify: `velib-explorer/velib/ui.py` (add snapshot loaders)

**Interfaces:**
- Consumes: `poller.load_snapshots`, `rentals.infer_events`, `demand.estimate_rates`, `demand.rate_lookup`, `detect.rank_stations`, `validate.evaluate`, `validate.label_stations`
- Produces: `ui.load_snapshot_data(city) -> tuple[DataFrame, DataFrame, dict]` cached with `@st.cache_data`

- [ ] **Step 1: Add the cached loader to `ui.py`**

Append to `velib-explorer/velib/ui.py`:

```python
@st.cache_data(show_spinner=False)
def load_snapshot_data(city):
    """Snapshots, inferred events and demand rates for one city. Cached together
    because the three are always wanted at once and the middle two are derived."""
    from velib import demand, poller, rentals
    snapshots = poller.load_snapshots(city)
    if snapshots.empty:
        return snapshots, rentals.infer_events(snapshots), {}
    events = rentals.infer_events(snapshots)
    rates = demand.rate_lookup(demand.estimate_rates(events))
    return snapshots, events, rates


def snapshot_cities():
    """Cities that actually have collected data on disk."""
    from velib import poller
    directory = poller.SNAPSHOT_DIR
    if not directory.is_dir():
        return []
    return sorted(p.name for p in directory.iterdir()
                  if p.is_dir() and any(p.glob("*.parquet")))
```

- [ ] **Step 2: Write the page**

```python
# velib-explorer/pages/6_Broken_bikes.py
"""The morning round: which stations a mechanic should visit, and whether we
can prove the ranking is better than guessing."""

import sys
from pathlib import Path

import pandas as pd
import plotly.express as px
import pydeck as pdk
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from velib import detect, ui, validate  # noqa: E402

st.set_page_config(page_title="Broken bikes", page_icon="🔧", layout="wide")
st.title("Broken bikes — the morning round")

cities = ui.snapshot_cities()
if not cities:
    st.error("No snapshots collected yet. Start the poller:\n\n"
             "`cd velib-explorer && ./run_poller.sh &`")
    st.stop()

city = st.sidebar.selectbox("City", cities, index=cities.index("paris")
                            if "paris" in cities else 0)
weight_gap = st.sidebar.slider(
    "Weight on the dock gap (vs Kaspi staleness)", 0.0, 1.0, 0.5, 0.05)
min_bikes = st.sidebar.number_input("Minimum bikes at the station", 0, 20, 1)
top_k = st.sidebar.number_input("Stations on the round", 5, 100, 20, 5)

snapshots, events, rates = ui.load_snapshot_data(city)
if snapshots.empty:
    st.warning("No data for this city yet.")
    st.stop()

hours = (snapshots["ts"].max() - snapshots["ts"].min()).total_seconds() / 3600
cols = st.columns(4)
cols[0].metric("Stations", f"{snapshots['station_id'].nunique():,}")
cols[1].metric("Polls", f"{snapshots['ts'].nunique():,}")
cols[2].metric("Hours observed", f"{hours:.1f}")
clean = (events["kind"] == "clean").mean() * 100 if len(events) else 0
cols[3].metric("Usable intervals", f"{clean:.0f}%")

if clean < 20:
    st.warning(
        f"Only {clean:.0f}% of intervals are usable — the rest are rebalancing "
        "vans, capacity changes or stations that stopped renting. The staleness "
        "signal rests on the usable ones, so treat it cautiously and lean on the "
        "dock gap until more data accumulates."
    )

ranked = detect.rank_stations(snapshots, events, rates,
                              weight_gap=weight_gap, min_bikes=min_bikes)

st.subheader(f"Top {top_k} stations to visit")
st.caption("Score blends the dock gap with the probability that a would-be renter "
           "arrived during the station's no-rental spell, times the bikes at risk.")

table = ranked.head(top_k)[
    ["station_name", "bikes", "capacity", "gap", "idle_minutes", "staleness",
     "gap_score", "score", "flags"]].rename(columns={
        "station_name": "Station", "bikes": "Bikes", "capacity": "Capacity",
        "gap": "Dock gap", "idle_minutes": "Idle (min)",
        "staleness": "Staleness", "gap_score": "Gap score", "score": "Score",
        "flags": "Flags"})
st.dataframe(table.round(3), width="stretch", hide_index=True, height=440)

st.download_button("Download the round as CSV",
                   ranked.head(top_k).to_csv(index=False).encode(),
                   file_name=f"morning-round-{city}.csv", mime="text/csv")

mappable = ranked.head(top_k).dropna(subset=["lat", "lon"]).copy()
if not mappable.empty:
    ceiling = max(float(mappable["score"].max()), 1e-6)
    share = (mappable["score"] / ceiling).clip(0, 1)
    mappable["r"] = (255 * share).astype(int)
    mappable["g"] = (180 * (1 - share)).astype(int)
    mappable["b"] = 60
    mappable["radius"] = 60 + 240 * share
    st.pydeck_chart(pdk.Deck(
        layers=[pdk.Layer("ScatterplotLayer", data=mappable,
                          get_position="[lon, lat]",
                          get_fill_color="[r, g, b, 190]", get_radius="radius",
                          pickable=True, radius_min_pixels=4)],
        initial_view_state=pdk.ViewState(
            latitude=float(mappable["lat"].mean()),
            longitude=float(mappable["lon"].mean()), zoom=11),
        tooltip={"text": "{station_name}\nscore {score}\ngap {gap}"},
        map_style=None))

st.divider()
st.subheader("Does it beat guessing?")

if city != "lyon":
    st.info("Vélib' publishes no disabled-bike counts, so the ranking cannot be "
            "scored on Paris. Switch to Lyon, whose feed publishes "
            "`num_vehicles_disabled`, to see whether the method works at all.")
else:
    labels = validate.label_stations(snapshots)
    base = labels["has_disabled"].mean() * 100
    st.caption(
        f"{base:.0f}% of Lyon stations currently have at least one disabled "
        f"vehicle, so a random pick of {top_k} already scores about "
        f"{base/100:.2f}. The detector has to beat that, not zero."
    )
    table = validate.evaluate(snapshots, events, rates, k=int(top_k),
                              weight_gap=weight_gap, min_bikes=min_bikes)
    st.dataframe(table.round(3), width="stretch", hide_index=True)

    fig = px.bar(table, x="method", y="precision_at_k", text_auto=".2f",
                 color="method", labels={"precision_at_k": f"precision@{top_k}",
                                         "method": ""})
    fig.add_hline(y=base / 100, line_dash="dash",
                  annotation_text="random baseline")
    fig.update_layout(height=380, showlegend=False)
    st.plotly_chart(fig, width="stretch")

    combined = table.loc[table["method"] == "combined", "lift_over_random"]
    if len(combined) and pd.notna(combined.iloc[0]):
        lift = float(combined.iloc[0])
        if lift < 1.2:
            st.error(f"Lift {lift:.2f}. The detector is not beating chance. "
                     "The honest finding is that the public feed is too coarse.")
        elif lift < 1.5:
            st.warning(f"Lift {lift:.2f}. Promising, but collect more data "
                       "before claiming anything.")
        else:
            st.success(f"Lift {lift:.2f} over random.")

st.divider()
st.caption(
    "Method: dock gap = capacity − bikes − free docks. Staleness = "
    "1 − exp(−μ·t), μ estimated per station and hour from observed rentals, "
    "shrunk toward the network mean (Kaspi, Raviv & Tzur 2016, *Omega* 65:10–16). "
    "Disabled counts are read only for scoring, never by the detector."
)
```

- [ ] **Step 3: Smoke-test the page**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 pages/6_Broken_bikes.py 2>&1 | grep -iE "traceback|Error" -A5 | head -20
echo "(clean if nothing above)"
python3 -m pytest -q 2>&1 | tail -3
```

Expected: no traceback, all tests pass.

- [ ] **Step 4: Restart the app and check the page renders**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
pkill -f "streamlit run app.py" 2>/dev/null; sleep 2
nohup python3 -m streamlit run app.py --server.headless true \
  --server.address 127.0.0.1 --server.port 8501 \
  --browser.gatherUsageStats false > /tmp/st.log 2>&1 &
disown
sleep 6
curl -s http://127.0.0.1:8501/_stcore/health
```

Expected: `ok`. Open http://127.0.0.1:8501, select "Broken bikes", switch the city
to Lyon and confirm the validation panel renders with the baseline line.

- [ ] **Step 5: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git add velib-explorer/pages/6_Broken_bikes.py velib-explorer/velib/ui.py
git commit -m "feat(detector): morning-round page with Lyon validation panel

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>"
```

---

### Task 8: Parameter sweep and the MFP write-up

**Files:**
- Create: `velib-explorer/velib/sweep.py`
- Create: `velib-explorer/tests/test_sweep.py`
- Create: `docs/validation-log.md`
- Modify: `velib-explorer/README.md`

**Interfaces:**
- Consumes: `validate.evaluate`, `poller.load_snapshots`, `rentals.infer_events`, `demand.estimate_rates`
- Produces: `sweep_weights(snapshots, events, rates, weights=None, k=20) -> pandas.DataFrame` with `("weight_gap","precision_at_k","lift_over_random")`

- [ ] **Step 1: Write the failing test**

```python
# velib-explorer/tests/test_sweep.py
from datetime import datetime, timedelta, timezone

import pandas as pd

from velib import feeds, rentals, sweep

T0 = datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc)


def snap(offset_min, station, bikes=7, docks=13, capacity=20, disabled=0):
    ts = T0 + timedelta(minutes=offset_min)
    return {
        "ts": pd.Timestamp(ts), "city": "lyon", "station_id": station,
        "station_name": f"S{station}", "lat": 45.7, "lon": 4.8,
        "capacity": capacity, "mechanical": bikes, "ebike": 0, "bikes": bikes,
        "docks_free": docks, "disabled_bikes": disabled, "disabled_docks": 0,
        "is_installed": True, "is_renting": True, "is_returning": True,
        "last_reported": pd.Timestamp(ts),
    }


def build():
    rows = []
    for m in range(0, 61, 10):
        rows.append(snap(m, "hit", bikes=7, docks=10, disabled=3))
        rows.append(snap(m, "miss", bikes=7, docks=13, disabled=0))
    snaps = pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))
    return snaps, rentals.infer_events(snaps), {("hit", 8): 6.0, ("miss", 8): 6.0}


def test_sweep_covers_every_requested_weight():
    snaps, events, rates = build()
    out = sweep.sweep_weights(snaps, events, rates, weights=[0.0, 0.5, 1.0], k=1)
    assert list(out["weight_gap"]) == [0.0, 0.5, 1.0]
    assert "precision_at_k" in out.columns
    assert "lift_over_random" in out.columns


def test_sweep_has_a_default_grid():
    snaps, events, rates = build()
    out = sweep.sweep_weights(snaps, events, rates, k=1)
    assert len(out) >= 5
    assert out["weight_gap"].min() == 0.0
    assert out["weight_gap"].max() == 1.0


def test_sweep_of_empty_data_returns_the_schema():
    empty = pd.DataFrame(columns=list(feeds.SNAPSHOT_COLUMNS))
    out = sweep.sweep_weights(empty, rentals.infer_events(empty), {})
    assert list(out.columns) == ["weight_gap", "precision_at_k", "lift_over_random"]
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd velib-explorer && python3 -m pytest tests/test_sweep.py -q`
Expected: `ImportError: cannot import name 'sweep'`.

- [ ] **Step 3: Implement `sweep.py`**

```python
# velib-explorer/velib/sweep.py
"""
Sweep the blend weight to find where the two signals help each other.

Read the shape, not the peak. With a few days of data the best single weight is
mostly noise; what matters is whether the middle of the curve beats both ends,
because that is what says the gap and staleness carry different information.
"""

import numpy as np
import pandas as pd

from velib import validate

COLUMNS = ["weight_gap", "precision_at_k", "lift_over_random"]
DEFAULT_WEIGHTS = (0.0, 0.1, 0.25, 0.4, 0.5, 0.6, 0.75, 0.9, 1.0)


def sweep_weights(snapshots, events, rates, weights=None, k=20, **kwargs):
    if snapshots.empty:
        return pd.DataFrame(columns=COLUMNS)
    weights = list(DEFAULT_WEIGHTS if weights is None else weights)
    labels = validate.label_stations(snapshots)
    random_precision = validate.baseline_random(labels, k=k)
    rows = []
    for weight in weights:
        table = validate.evaluate(snapshots, events, rates, k=k,
                                  weight_gap=weight, **kwargs)
        precision = float(
            table.loc[table["method"] == "combined", "precision_at_k"].iloc[0])
        lift = precision / random_precision if random_precision else np.nan
        rows.append({"weight_gap": weight, "precision_at_k": precision,
                     "lift_over_random": lift})
    return pd.DataFrame(rows, columns=COLUMNS)
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd velib-explorer && python3 -m pytest tests/test_sweep.py -q`
Expected: 3 passed.

- [ ] **Step 5: Run the sweep and write the validation log**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 -c "
import sys; sys.path.insert(0,'.')
from velib import poller, rentals, demand, validate, sweep
snaps = poller.load_snapshots('lyon')
events = rentals.infer_events(snaps)
rates = demand.rate_lookup(demand.estimate_rates(events))
hours = (snaps.ts.max()-snaps.ts.min()).total_seconds()/3600
labels = validate.label_stations(snaps)
print('## Lyon validation')
print()
print('- data:', len(snaps), 'rows,', snaps.ts.nunique(), 'polls, %.1f hours' % hours)
print('- window:', snaps.ts.min(), '->', snaps.ts.max())
print('- base rate: %.1f%% of %d stations have a disabled vehicle' % (100*labels.has_disabled.mean(), len(labels)))
print()
print('### precision@20')
print()
print(validate.evaluate(snaps, events, rates, k=20).round(3).to_markdown(index=False))
print()
print('### blend weight sweep')
print()
print(sweep.sweep_weights(snaps, events, rates, k=20).round(3).to_markdown(index=False))
" | tee ../docs/validation-log.md
```

- [ ] **Step 6: Write the conclusion into the log**

Append to `docs/validation-log.md` a short section headed `## Verdict`, written
against the thresholds fixed in Task 6 Step 5, stating: the lift, whether the
combined score beat both single signals, how many hours of data it rests on, and
what the MFP claim therefore is. **If the lift is below 1.2, write that the
detector did not beat chance and that the finding is the 2× over-count of the
dock gap.** A negative result honestly reported is a valid MFP outcome and a
better pitch than an overclaim that an examiner can puncture.

- [ ] **Step 7: Document it in the README**

Append to `velib-explorer/README.md`:

```markdown
## Broken-bike detector

Ranks stations for mechanics' morning rounds from public GBFS data alone.

    ./run_poller.sh &          # collect Paris + Lyon every 2 min
    streamlit run app.py       # "Broken bikes" page

Two signals: the dock gap (`capacity − bikes − free docks`) and a Kaspi staleness
score (`1 − exp(−μ·t)`, μ estimated per station-hour from observed rentals).
Neither works alone — the gap cannot tell a broken bike from a broken dock, and
staleness cannot tell a broken bike from a station nobody visits.

Validated on Lyon, whose GBFS publishes `num_vehicles_disabled`. Vélib' does not,
which is why Lyon is the test set and Paris is the application. Results and the
honest baselines are in `docs/validation-log.md`.

**The baseline is high.** About 45% of Lyon stations have a disabled vehicle at
any moment, so random precision@20 is already ~0.45. Read the lift over random,
never the raw precision.

**Do not trust `last_reported`.** In both feeds it is a per-station hardware
heartbeat that lags the data badly — it advances for 0-3 stations a minute while
bike counts change for hundreds. The availability numbers are genuinely live at
minute resolution, which is what makes rental inference possible at all.
```

- [ ] **Step 8: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git add velib-explorer/velib/sweep.py velib-explorer/tests/test_sweep.py \
        docs/validation-log.md velib-explorer/README.md
git commit -m "feat(detector): blend-weight sweep and validation write-up

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>"
```

---

### Task 9: The field-walk pack — blind Paris validation

Lyon proves the method against published labels. Paris is where it would actually
be used, and Paris has no labels, so the only ground truth is a person walking to
a station and trying to rent the bikes. The vault's MFP definition for this idea
is "precision@20 on Lyon **and hit rate at the top Paris stations**" — Task 6
delivers the first half, this task delivers the second.

**A correction to the walk protocol, and why.** The vault note says: *"Before
leaving, note the dock gap and idea 4 score for each station on the route."* Do
not put those on the sheet the walkers carry. The test compares the top 10
ranked stations against 10 random controls; a walker who knows which is which
will look harder at the ranked ones and find more faults there, which is exactly
the result the test is supposed to earn. The scores go in a key file that stays
closed until the results are entered. The pre-walk values are still recorded —
just not visible in the field.

**Files:**
- Create: `velib-explorer/velib/fieldwork.py`
- Create: `velib-explorer/tests/test_fieldwork.py`
- Modify: `velib-explorer/pages/6_Broken_bikes.py` (add the pack download)

**Interfaces:**
- Consumes: `detect.rank_stations(...)` output
- Produces:
  - `SHEET_COLUMNS: tuple[str, ...]` — the blind field sheet, matching the vault's shared-sheet columns
  - `build_walk(ranked, n_top=10, n_control=10, seed=None) -> tuple[pandas.DataFrame, pandas.DataFrame]` returning `(sheet, key)`
  - `score_walk(results: pandas.DataFrame, key: pandas.DataFrame) -> dict`

- [ ] **Step 1: Write the failing test**

```python
# velib-explorer/tests/test_fieldwork.py
import pandas as pd
import pytest

from velib import fieldwork


def ranked(n=40):
    return pd.DataFrame({
        "station_id": [f"S{i:03d}" for i in range(n)],
        "city": "paris",
        "station_name": [f"Station {i}" for i in range(n)],
        "lat": [48.85 + i / 1000 for i in range(n)],
        "lon": [2.34 + i / 1000 for i in range(n)],
        "bikes": [10] * n,
        "capacity": [20] * n,
        "gap": list(range(n, 0, -1)),
        "idle_minutes": [30.0] * n,
        "staleness": [0.5] * n,
        "gap_score": [0.5] * n,
        "score": [float(n - i) for i in range(n)],
        "suspect_bikes": [10.0] * n,
        "flags": [""] * n,
    })


def test_walk_has_the_requested_number_of_each_group():
    sheet, key = fieldwork.build_walk(ranked(), n_top=10, n_control=10, seed=1)
    assert len(sheet) == 20
    assert (key["group"] == "top").sum() == 10
    assert (key["group"] == "control").sum() == 10


def test_the_field_sheet_does_not_reveal_the_group():
    """
    Blinding is the point. A walker who knows which stations are ranked will look
    harder at them and manufacture the result the test is meant to earn.
    """
    sheet, key = fieldwork.build_walk(ranked(), seed=1)
    leaks = {"group", "score", "gap", "staleness", "gap_score", "rank",
             "suspect_bikes", "idle_minutes"}
    assert not (leaks & set(sheet.columns)), f"sheet leaks: {leaks & set(sheet.columns)}"


def test_the_key_retains_the_pre_walk_values():
    """The vault protocol wants gap and score recorded before leaving; they live
    here rather than on the sheet."""
    sheet, key = fieldwork.build_walk(ranked(), seed=1)
    for column in ("walk_id", "station_id", "group", "score", "gap"):
        assert column in key.columns


def test_the_sheet_carries_the_vault_shared_sheet_columns():
    sheet, _ = fieldwork.build_walk(ranked(), seed=1)
    for column in ("station_code", "time", "bike_number", "type",
                   "saddle_reversed", "rentable", "fault_found",
                   "wheel_damage_front", "wheel_damage_rear", "photo_link"):
        assert column in sheet.columns


def test_controls_are_never_drawn_from_the_top_group():
    sheet, key = fieldwork.build_walk(ranked(), n_top=10, n_control=10, seed=3)
    top = set(key[key["group"] == "top"]["station_id"])
    control = set(key[key["group"] == "control"]["station_id"])
    assert not (top & control)


def test_the_top_group_really_is_the_highest_scoring():
    _, key = fieldwork.build_walk(ranked(), n_top=5, n_control=5, seed=1)
    top = key[key["group"] == "top"]
    assert set(top["station_id"]) == {f"S{i:03d}" for i in range(5)}


def test_the_sheet_order_is_shuffled_not_by_rank():
    """If the sheet is in score order the blinding is cosmetic."""
    sheet, key = fieldwork.build_walk(ranked(), n_top=10, n_control=10, seed=7)
    order = sheet["walk_id"].tolist()
    lookup = key.set_index("walk_id")["group"].to_dict()
    groups = [lookup[w] for w in order]
    assert groups != sorted(groups, key=lambda g: g != "top"), "still grouped by rank"


def test_the_walk_is_reproducible_for_a_seed():
    a, _ = fieldwork.build_walk(ranked(), seed=42)
    b, _ = fieldwork.build_walk(ranked(), seed=42)
    pd.testing.assert_frame_equal(a, b)


def test_scoring_computes_hit_rate_per_group():
    _, key = fieldwork.build_walk(ranked(), n_top=2, n_control=2, seed=1)
    results = key[["walk_id"]].copy()
    groups = key.set_index("walk_id")["group"].to_dict()
    # both top stations faulty, neither control faulty
    results["fault_found"] = [1 if groups[w] == "top" else 0
                              for w in results["walk_id"]]
    out = fieldwork.score_walk(results, key)
    assert out["top_hit_rate"] == pytest.approx(1.0)
    assert out["control_hit_rate"] == pytest.approx(0.0)
    assert out["difference"] == pytest.approx(1.0)


def test_scoring_a_null_result_reports_no_difference():
    """The detector being useless must be expressible, not a crash."""
    _, key = fieldwork.build_walk(ranked(), n_top=4, n_control=4, seed=1)
    results = key[["walk_id"]].copy()
    results["fault_found"] = [1, 0, 1, 0, 1, 0, 1, 0]
    out = fieldwork.score_walk(results, key)
    assert out["difference"] == pytest.approx(
        out["top_hit_rate"] - out["control_hit_rate"])
    assert out["n_top"] == 4 and out["n_control"] == 4


def test_scoring_ignores_rows_with_no_verdict():
    _, key = fieldwork.build_walk(ranked(), n_top=2, n_control=2, seed=1)
    results = key[["walk_id"]].copy()
    results["fault_found"] = [1, None, 0, None]
    out = fieldwork.score_walk(results, key)
    assert out["n_top"] + out["n_control"] == 2, "unvisited stations are not zeros"
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `cd velib-explorer && python3 -m pytest tests/test_fieldwork.py -q`
Expected: `ImportError: cannot import name 'fieldwork'`.

- [ ] **Step 3: Implement `fieldwork.py`**

```python
# velib-explorer/velib/fieldwork.py
"""
Turn a ranking into a blind field test.

Paris publishes no disabled counts, so the only ground truth is someone walking
to a station and trying to rent the bikes. The test is the top N ranked stations
against N random controls, and it is worth nothing unless the walker cannot tell
them apart: knowing which station is "supposed" to be broken changes how hard you
look. So the sheet carries no scores and is shuffled, and the mapping lives in a
key file that stays shut until the results are typed up.
"""

import numpy as np
import pandas as pd

# The columns of the shared sheet named in the project notes, plus what a walker
# needs to find the station. Deliberately no score, gap or group.
SHEET_COLUMNS = (
    "walk_id", "station_code", "station_name", "lat", "lon",
    "time", "bike_number", "type", "saddle_reversed", "rentable",
    "fault_found", "wheel_damage_front", "wheel_damage_rear", "photo_link",
)

KEY_COLUMNS = ("walk_id", "station_id", "station_name", "group", "rank",
               "score", "gap", "staleness", "idle_minutes")


def build_walk(ranked, n_top=10, n_control=10, seed=None):
    """
    Return (sheet, key).

    sheet: blind, shuffled, ready to print and carry.
    key:   which walk_id was ranked and which was a control, plus the pre-walk
           scores. Do not open until the results are entered.
    """
    if ranked.empty:
        return (pd.DataFrame(columns=list(SHEET_COLUMNS)),
                pd.DataFrame(columns=list(KEY_COLUMNS)))

    ordered = ranked.sort_values("score", ascending=False).reset_index(drop=True)
    top = ordered.head(n_top).assign(group="top", rank=range(1, min(n_top, len(ordered)) + 1))

    remainder = ordered.iloc[len(top):]
    take = min(n_control, len(remainder))
    control = remainder.sample(n=take, random_state=seed) if take else remainder
    control = control.assign(group="control", rank=pd.NA)

    combined = pd.concat([top, control], ignore_index=True)
    rng = np.random.default_rng(seed)
    combined = combined.iloc[rng.permutation(len(combined))].reset_index(drop=True)
    combined["walk_id"] = [f"W{i + 1:02d}" for i in range(len(combined))]

    sheet = pd.DataFrame({
        "walk_id": combined["walk_id"],
        "station_code": combined["station_id"],
        "station_name": combined["station_name"],
        "lat": combined["lat"],
        "lon": combined["lon"],
    })
    for column in ("time", "bike_number", "type", "saddle_reversed", "rentable",
                   "fault_found", "wheel_damage_front", "wheel_damage_rear",
                   "photo_link"):
        sheet[column] = ""
    sheet = sheet[list(SHEET_COLUMNS)]

    key = combined[["walk_id", "station_id", "station_name", "group", "rank",
                    "score", "gap", "staleness", "idle_minutes"]].copy()
    return sheet, key[list(KEY_COLUMNS)]


def score_walk(results, key):
    """
    Hit rate at ranked stations against controls.

    results needs walk_id and fault_found (1/0, blank if not visited). A station
    nobody reached is dropped, not counted as fault-free.
    """
    merged = results.merge(key[["walk_id", "group"]], on="walk_id", how="inner")
    merged = merged[merged["fault_found"].notna()]
    merged["fault_found"] = merged["fault_found"].astype(float)

    top = merged[merged["group"] == "top"]["fault_found"]
    control = merged[merged["group"] == "control"]["fault_found"]
    top_rate = float(top.mean()) if len(top) else float("nan")
    control_rate = float(control.mean()) if len(control) else float("nan")
    return {
        "n_top": int(len(top)),
        "n_control": int(len(control)),
        "top_hit_rate": top_rate,
        "control_hit_rate": control_rate,
        "difference": top_rate - control_rate,
    }
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `cd velib-explorer && python3 -m pytest tests/test_fieldwork.py -q`
Expected: 11 passed.

- [ ] **Step 5: Add the pack download to the page**

Insert into `velib-explorer/pages/6_Broken_bikes.py`, immediately after the
existing `st.download_button` for the morning round:

```python
st.divider()
st.subheader("Field-walk pack")
st.caption(
    "Paris publishes no disabled counts, so the only ground truth is walking to "
    "a station and trying to rent the bikes. This builds a blind test: the top "
    "ranked stations mixed with random controls, shuffled, with no scores on the "
    "sheet. Keep the key closed until the results are entered."
)
pack = st.columns(3)
n_top = pack[0].number_input("Ranked stations", 3, 30, 10, key="walk_top")
n_control = pack[1].number_input("Random controls", 3, 30, 10, key="walk_control")
seed = pack[2].number_input("Seed", 0, 9999, 1, key="walk_seed")

sheet, key = fieldwork.build_walk(ranked, n_top=int(n_top),
                                  n_control=int(n_control), seed=int(seed))
if sheet.empty:
    st.info("No ranked stations yet.")
else:
    left, right = st.columns(2)
    left.download_button("Field sheet (take this)",
                         sheet.to_csv(index=False).encode(),
                         file_name=f"walk-sheet-{city}.csv", mime="text/csv")
    right.download_button("Key (do not open until after the walk)",
                          key.to_csv(index=False).encode(),
                          file_name=f"walk-key-{city}.csv", mime="text/csv")
    st.dataframe(sheet, width="stretch", hide_index=True, height=300)

    with st.expander("Enter results and score the walk"):
        uploaded = st.file_uploader("Completed field sheet (CSV)", type="csv")
        if uploaded is not None:
            outcome = fieldwork.score_walk(pd.read_csv(uploaded), key)
            cells = st.columns(3)
            cells[0].metric("Ranked stations with a fault",
                            f"{outcome['top_hit_rate']:.0%}",
                            f"n={outcome['n_top']}")
            cells[1].metric("Controls with a fault",
                            f"{outcome['control_hit_rate']:.0%}",
                            f"n={outcome['n_control']}")
            cells[2].metric("Difference", f"{outcome['difference']:+.0%}")
            if outcome["difference"] <= 0:
                st.error("The ranking did no better than picking at random. "
                         "Report that.")
```

Add `fieldwork` to the page's import line:

```python
from velib import detect, fieldwork, ui, validate  # noqa: E402
```

- [ ] **Step 6: Smoke-test and verify the sheet is really blind**

```bash
cd "/Users/fred/Documents/sustainable innovation/velib-explorer"
python3 pages/6_Broken_bikes.py 2>&1 | grep -iE "traceback|Error" -A5 | head -20
echo "(clean if nothing above)"
python3 -m pytest -q 2>&1 | tail -3
python3 -c "
import sys; sys.path.insert(0,'.')
import pandas as pd
from velib import fieldwork
r = pd.DataFrame({'station_id':[f'S{i}' for i in range(30)],'city':'paris',
  'station_name':[f'St {i}' for i in range(30)],'lat':48.85,'lon':2.34,
  'bikes':10,'capacity':20,'gap':range(30,0,-1),'idle_minutes':30.0,
  'staleness':0.5,'gap_score':0.5,'score':[float(30-i) for i in range(30)],
  'suspect_bikes':10.0,'flags':''})
sheet, key = fieldwork.build_walk(r, seed=1)
print('sheet columns:', list(sheet.columns))
assert not ({'score','gap','group','rank'} & set(sheet.columns))
print('blind: OK — no score, gap, group or rank on the sheet')
print(sheet.head(4)[['walk_id','station_code','station_name']].to_string(index=False))
"
```

- [ ] **Step 7: Commit**

```bash
cd "/Users/fred/Documents/sustainable innovation"
git add velib-explorer/velib/fieldwork.py velib-explorer/tests/test_fieldwork.py \
        velib-explorer/pages/6_Broken_bikes.py
git commit -m "feat(detector): blind field-walk pack for Paris validation

Paris has no published labels, so the ground truth is a walk. Top-ranked
stations are mixed with random controls and shuffled, with scores held in a
separate key, so the walker cannot find the result the test is meant to earn.

Co-Authored-By: Claude Opus 5 (1M context) <noreply@anthropic.com>"
```

---

## Self-Review

**1. Spec coverage**

| Spec requirement | Task |
|---|---|
| Poll `station_status`, store snapshots, split by type | 1, 2 |
| Mark a rental where bikes drop and docks rise | 3 |
| Estimate hourly demand using only periods with bikes | 4 |
| Score `1 − exp(−Σ μ·t)` | 5 |
| Add the dock gap and its persistence | 5 |
| Rank by score × suspect bikes × demand | 5 |
| Flag negative gaps and stale `last_reported` | 5 |
| All thresholds are tunable parameters | 1–5, and the page's sliders |
| Validate blind on Lyon, precision@20 | 6 |
| Hit rate at the top Paris stations (vault MFP definition) | 9 |
| Paris field test: top 10 vs 10 random stations | 9 |
| Field-walk sheet in the project's shared-sheet columns | 9 |
| Handle both GBFS dialects | 1 |
| Never leak labels into scoring | 5 (test), 6 |
| Ranked morning list for mechanics | 7 |
| MFP feasibility artefact | 7, 8, 9 |

Gaps accepted knowingly:

1. The spec's step 5 says "and how long it has persisted" for the dock gap;
   Task 5 scores the *current* gap only, saturating at 6. Gap persistence needs
   several days of history to be meaningful and would add a parameter the
   validation cannot yet discriminate on. Revisit after Task 8 if the lift is
   marginal.
2. The vault's third Idea 4 test — "at 10 stations with a gap, count locked bikes
   against empty out-of-service docks" — is a pure counting exercise on the walk
   and needs no code beyond the Task 9 sheet, whose `bike_number`, `type` and
   `rentable` columns record it. It is in the field protocol, not the software.

**Schedule fit** (from the vault's "Schedule to Demo Day"): polling is meant to
start in the week of 5–11 Oct and the Idea 4 code written 12–18 Oct, with field
walks in the same window. Tasks 1–2 should therefore run now rather than in
October: every extra day of Lyon history makes Task 6 more credible, and the
poller costs nothing to leave running. Tasks 3–8 fit the 12–18 Oct slot; Task 9
produces the pack the walks need, so it must be done *before* the first walk, not
after.

**2. Placeholder scan** — no TBDs, no "add error handling", no "similar to Task
N". Every code step carries runnable code. Every test step carries real
assertions.

**3. Type consistency** — `station_id` is a string everywhere, set in
`feeds._finish` and relied on by `rentals`, `detect`, `validate`. `SNAPSHOT_COLUMNS`,
`EVENT_COLUMNS`, `RANKING_COLUMNS` are each defined once and imported. `rates` is
`dict[(station_id, hour)] -> float` from `demand.rate_lookup`, consumed by
`detect.staleness_score` and `detect.rank_stations` with that exact shape.
`weight_gap` means the same thing in `detect`, `validate` and `sweep`.
`KIND_CLEAN`/`KIND_AMBIGUOUS`/`KIND_STALE` are defined in `rentals` and imported
by `demand`.

**Risk flagged for the executor:** Task 6 can legitimately fail. If it does, do
not tune parameters until it passes — that is fitting the test set. Report the
negative result and move the pitch to the 2× over-count finding.
