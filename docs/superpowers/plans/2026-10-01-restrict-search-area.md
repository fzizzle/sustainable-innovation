# Restrict Collection to a Study Area Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clip every Paris Vélib' source — the live detector poller and all three explorer sources — to a central-Paris bounding box, so the collected and built data is a fraction of the ~1,450-station network.

**Architecture:** One geographic region lives in `velib/config.py` as a `Region` value (`REGION`) with a `clip(frame)` method. The clip is applied only at the two boundaries that *write stored data* — `feeds.fetch_snapshot` (the detector's collection path) and `build.py` (the explorer's build path). The pure parsers (`feeds.parse_paris`) and loaders (`loaders.load_*`) stay untouched, so their unit tests keep testing parsing, not geography. **Lyon is never clipped** — it is the detector's ground-truth validation city, and a Paris box would wipe it out — so the clip is gated per-city.

**Tech Stack:** Python 3, pandas, pyarrow, pytest. Streamlit app (no UI change needed — pages read whatever data exists).

---

## Chosen study area

**Central Paris core** (the dense, highest-Vélib'-traffic belt, roughly arrondissements 1–11):

```
min_lat 48.845   max_lat 48.875
min_lon 2.320    max_lon 2.400
```

Reference points used in tests (from `tests/fixtures/paris_information.json`):
- **Inside:** `Saint-Sulpice` (48.85165, 2.33081), station code `6003`.
- **Outside (west):** `Benjamin Godard - Victor Hugo` (48.86598, 2.27572), code `16107` — lon 2.27572 < 2.320.
- **Outside (south):** `Hôpital Mondor` (48.79892, 2.45375), code `40001` — lat 48.79892 < 48.845.

To widen/disable later: edit `config.REGION` (set it to `None` to collect the whole métropole again).

---

## File Structure

- `velib-explorer/velib/config.py` — **modify.** Add `Region` NamedTuple (with `contains` + `clip`) and the `REGION` constant. This is the single source of truth for the study area.
- `velib-explorer/velib/feeds.py` — **modify.** Add `restrict_to_region` flag to `CityFeed`; apply `REGION.clip` in `fetch_snapshot` for Paris only.
- `velib-explorer/velib/build.py` — **modify.** Add a `_restrict` helper; clip archive chunks and the kaggle/live frames before writing.
- `velib-explorer/tests/test_config.py` — **modify.** Add region unit tests.
- `velib-explorer/tests/test_feeds.py` — **modify.** Add a `fetch_snapshot` clip test (Paris clipped, Lyon not).
- `velib-explorer/tests/test_build.py` — **modify.** Move the archive sample into the box; add a drop-out-of-region test for archive and live.
- `velib-explorer/README.md` — **modify.** Document the study area.
- `docs/broken-bike-detector-build-log.md` — **modify.** Record the ruling.

---

## Task 0: Environment

**Files:** none.

- [ ] **Step 1: Create a venv and install deps**

Run:
```bash
cd velib-explorer
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements.txt pytest
```
Expected: pandas, pyarrow, streamlit, pytest install cleanly.

- [ ] **Step 2: Confirm the baseline of the tests we will touch**

Run: `python3 -m pytest tests/test_feeds.py tests/test_build.py tests/test_loaders.py tests/test_poller.py -q`
Expected: PASS. (`tests/test_config.py` has two tests — `test_raw_inputs_that_must_already_exist` — that require the gitignored `kaggle_velib_dec2025.parquet` / `velib_extended.csv`; if those raw files are absent they fail. That is pre-existing and unrelated to this change. Run `tests/test_config.py` with `-k "not raw_inputs"` throughout this plan.)

---

## Task 1: Add the study region to config

**Files:**
- Modify: `velib-explorer/velib/config.py`
- Test: `velib-explorer/tests/test_config.py`

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_config.py` (keep the existing `import pyarrow as pa` / `from velib import config`):

```python
import pandas as pd


def test_region_contains_is_an_inclusive_box():
    r = config.Region("test", min_lat=48.0, max_lat=49.0, min_lon=2.0, max_lon=3.0)
    assert r.contains(48.5, 2.5) is True or bool(r.contains(48.5, 2.5))
    assert not r.contains(47.9, 2.5)   # south of the box
    assert not r.contains(48.5, 3.1)   # east of the box
    assert bool(r.contains(48.0, 2.0)) and bool(r.contains(49.0, 3.0))  # edges included


def test_region_clip_drops_rows_outside_and_nan_coords():
    r = config.Region("test", min_lat=48.0, max_lat=49.0, min_lon=2.0, max_lon=3.0)
    frame = pd.DataFrame({
        "lat": [48.5, 47.0, 48.5, float("nan")],
        "lon": [2.5, 2.5, 3.5, 2.5],
        "tag": ["in", "south", "east", "nan"],
    })
    kept = r.clip(frame)
    assert kept["tag"].tolist() == ["in"]


def test_default_region_is_the_central_paris_core():
    r = config.REGION
    assert r is not None
    # Saint-Sulpice is inside; Benjamin Godard (west) and Hopital Mondor (south) are not.
    assert bool(r.contains(48.85165, 2.33081))
    assert not r.contains(48.86598, 2.27572)
    assert not r.contains(48.79892, 2.45375)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python3 -m pytest tests/test_config.py -k "region" -v`
Expected: FAIL — `AttributeError: module 'velib.config' has no attribute 'Region'`.

- [ ] **Step 3: Implement `Region` and `REGION`**

In `velib/config.py`, add `NamedTuple` to the imports and append the region definition after the existing functions.

Change the top import block from:
```python
from pathlib import Path

import pyarrow as pa
```
to:
```python
from pathlib import Path
from typing import NamedTuple

import pyarrow as pa
```

Append to the end of `velib/config.py`:
```python
class Region(NamedTuple):
    """An inclusive lat/lon bounding box, and the operations that clip to it."""

    name: str
    min_lat: float
    max_lat: float
    min_lon: float
    max_lon: float

    def contains(self, lat, lon):
        """Membership test. Works on scalars (-> bool) and pandas Series
        (-> boolean Series), so it drives both a single check and a vectorised
        clip. NaN coordinates compare False and so are excluded."""
        return ((lat >= self.min_lat) & (lat <= self.max_lat)
                & (lon >= self.min_lon) & (lon <= self.max_lon))

    def clip(self, frame, lat="lat", lon="lon"):
        """Return only the rows of `frame` whose (lat, lon) fall inside the box."""
        return frame[self.contains(frame[lat], frame[lon])]


# The study area. Every Paris source (live detector + all three explorer sources)
# is clipped to this box to keep the data manageable; it covers the dense,
# highest-traffic core of Paris (roughly arrondissements 1-11: Chatelet, Marais,
# Republique, Bastille, the big rail stations). Lyon is the detector's validation
# set and is never clipped. Set REGION = None to collect the whole metropole.
REGION = Region("central-paris", min_lat=48.845, max_lat=48.875,
                min_lon=2.320, max_lon=2.400)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python3 -m pytest tests/test_config.py -k "region" -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add velib/config.py tests/test_config.py
git commit -m "feat(config): define the central-Paris study region"
```

---

## Task 2: Clip the live detector to the region (Paris only, not Lyon)

**Files:**
- Modify: `velib-explorer/velib/feeds.py`
- Test: `velib-explorer/tests/test_feeds.py`

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_feeds.py` (it already has `import json`, `from pathlib import Path`, `from velib import feeds`, `load()`, `NOW`, `FIXTURES`). Add `from velib import config` to the imports, then append:

```python
class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return json.dumps(self._payload).encode("utf-8")


def _opener_for(information, status):
    def opener(url, timeout=45):
        return _FakeResponse(information if "information" in url else status)
    return opener


def test_fetch_snapshot_clips_paris_to_the_region():
    opener = _opener_for(load("paris_information.json"), load("paris_status.json"))
    df = feeds.fetch_snapshot("paris", now=NOW, opener=opener)
    # every surviving station sits inside the box
    assert bool(config.REGION.contains(df["lat"], df["lon"]).all())
    # Saint-Sulpice (inside) stays; Benjamin Godard (west) and Hopital Mondor
    # (south) are dropped.
    ids = set(df["station_id"])
    assert "6003" in ids
    assert "16107" not in ids
    assert "40001" not in ids


def test_fetch_snapshot_does_not_clip_lyon():
    opener = _opener_for(load("lyon_information.json"), load("lyon_status.json"))
    clipped = feeds.fetch_snapshot("lyon", now=NOW, opener=opener)
    whole = feeds.parse_lyon(load("lyon_information.json"),
                             load("lyon_status.json"), NOW)
    assert len(clipped) == len(whole), "Lyon is the validation set; never clipped"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python3 -m pytest tests/test_feeds.py -k "fetch_snapshot" -v`
Expected: FAIL — `test_fetch_snapshot_clips_paris_to_the_region` fails because `16107`/`40001` are still present (no clip yet).

- [ ] **Step 3: Add the `restrict_to_region` flag and apply the clip**

In `velib/feeds.py`, add `config` is already imported (`from velib import config`). Extend `CityFeed`:

```python
@dataclass(frozen=True)
class CityFeed:
    name: str
    information_url: str
    status_url: str
    parser: object
    has_labels: bool
    restrict_to_region: bool
```

Update the `CITIES` table so Paris is restricted and Lyon is not (add the trailing flag to each entry):

```python
CITIES = {
    "paris": CityFeed(
        "paris",
        "https://velib-metropole-opendata.smovengo.cloud/opendata/Velib_Metropole/station_information.json",
        "https://velib-metropole-opendata.smovengo.cloud/opendata/Velib_Metropole/station_status.json",
        parse_paris, False, True),
    "lyon": CityFeed(
        "lyon",
        "https://api.cyclocity.fr/contracts/lyon/gbfs/v3/station_information.json",
        "https://api.cyclocity.fr/contracts/lyon/gbfs/v3/station_status.json",
        parse_lyon, True, False),
}
```

Apply the clip in `fetch_snapshot`:

```python
def fetch_snapshot(city, now=None, opener=None):
    """Fetch both feeds for one city and return one snapshot frame."""
    feed = CITIES[city]
    now = now or datetime.now(timezone.utc)
    information = _get(feed.information_url, opener)
    status = _get(feed.status_url, opener)
    frame = feed.parser(information, status, now)
    if feed.restrict_to_region and config.REGION is not None:
        frame = config.REGION.clip(frame).reset_index(drop=True)
    return frame
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python3 -m pytest tests/test_feeds.py -v`
Expected: PASS — the two new tests pass and all existing `parse_paris`/`parse_lyon` tests still pass (they call the parsers directly, which are unchanged).

- [ ] **Step 5: Commit**

```bash
git add velib/feeds.py tests/test_feeds.py
git commit -m "feat(detector): clip the Paris feed to the study region, never Lyon"
```

---

## Task 3: Clip the explorer build (archive, kaggle, live)

**Files:**
- Modify: `velib-explorer/velib/build.py`
- Test: `velib-explorer/tests/test_build.py`

- [ ] **Step 1: Move the archive sample into the box and write the failing drop-tests**

In `tests/test_build.py`, first replace `ARCHIVE_SAMPLE` so its two stations sit **inside** the region (the existing streaming/schema tests assert 4 rows and keys `{alpha, beta}`, which must keep passing):

```python
ARCHIVE_SAMPLE = (
    '2020-11-26T12:59Z,10,0,0,Alpha,"48.85000,2.33000",True\n'
    '2020-11-26T12:59Z,10,5,5,Beta,"48.86000,2.35000",True\n'
    '2020-11-26T13:14Z,10,0,0,Alpha,"48.85000,2.33000",True\n'
    '2020-11-26T13:14Z,10,1,0,Beta,"48.86000,2.35000",True\n'
)
```

Then append two new tests. The archive test builds a zip with one in-box and one out-of-box station; the live test drives `build_source_parquet` with monkeypatched paths:

```python
import io


def test_build_archive_parquet_drops_out_of_region_rows(tmp_path):
    sample = (
        '2020-11-26T12:59Z,10,1,0,Inside,"48.85000,2.33000",True\n'   # in the box
        '2020-11-26T12:59Z,10,1,0,Outside,"48.20000,2.20000",True\n'  # far south-west
    )
    csv = tmp_path / config.ARCHIVE_CSV_NAME
    csv.write_text(sample, encoding="utf-8")
    zpath = tmp_path / "stations.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(csv, arcname=config.ARCHIVE_CSV_NAME)

    out = tmp_path / "archive2021.parquet"
    n = build.build_archive_parquet(zpath, out, chunksize=1)
    assert n == 1, "only the in-region station is written"
    df = pd.read_parquet(out)
    assert set(df["station_key"]) == {"inside"}


def test_build_source_parquet_clips_live_to_region(tmp_path, monkeypatch):
    live_csv = tmp_path / "velib_extended.csv"
    live_csv.write_text(
        "time,station_code,station_id,station_name,station_geo,capacity,"
        "available_mechanical,available_electrical,num_bikes_available,"
        "num_docks_available,dock_gap,is_installed,is_renting,is_returning,"
        "last_reported\n"
        '2026-09-25T12:23Z,6003,1,Saint-Sulpice,"48.85165,2.33081",20,'
        "5,5,10,10,0,1,1,1,1790337450\n"
        '2026-09-25T12:23Z,40001,2,Hopital Mondor,"48.79892,2.45375",28,'
        "0,0,0,16,12,1,0,1,1790337496\n",
        encoding="utf-8",
    )
    out = tmp_path / "live.parquet"
    monkeypatch.setattr(config, "LIVE_CSV", live_csv)
    monkeypatch.setattr(config, "source_parquet", lambda s: out)

    build.build_source_parquet("live")
    df = pd.read_parquet(out)
    assert set(df["station_id"]) == {1}, "only the in-region station survives"
```

(The `import io` line is harmless if unused; drop it if your linter objects.)

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python3 -m pytest tests/test_build.py -k "region" -v`
Expected: FAIL — both new tests fail (`build_archive_parquet` writes 2 rows; `build_source_parquet` writes 2 stations) because no clip exists yet.

- [ ] **Step 3: Add the `_restrict` helper and wire it into the build**

In `velib/build.py`, add the helper just below the imports (after the `ARCHIVE_SHA256` constant):

```python
def _restrict(frame):
    """Clip a unified frame to the study region (config.REGION); no-op if unset."""
    return config.REGION.clip(frame) if config.REGION is not None else frame
```

In `build_archive_parquet`, clip each chunk and skip empties. Change the loop body from:
```python
                for chunk in loaders.load_archive_chunks(handle, chunksize=chunksize):
                    table = pa.Table.from_pandas(chunk, schema=schema,
                                                 preserve_index=False)
                    if writer is None:
                        writer = pq.ParquetWriter(out_path, schema,
                                                  compression="zstd")
                    writer.write_table(table)
                    written += len(chunk)
                    print(f"  {written:,} rows", end="\r")
```
to:
```python
                for chunk in loaders.load_archive_chunks(handle, chunksize=chunksize):
                    chunk = _restrict(chunk)
                    if chunk.empty:
                        continue
                    table = pa.Table.from_pandas(chunk, schema=schema,
                                                 preserve_index=False)
                    if writer is None:
                        writer = pq.ParquetWriter(out_path, schema,
                                                  compression="zstd")
                    writer.write_table(table)
                    written += len(chunk)
                    print(f"  {written:,} rows", end="\r")
```

In `build_source_parquet`, clip the kaggle and live frames. Change:
```python
    elif source == "kaggle2025":
        loaders.load_kaggle(config.KAGGLE_PARQUET).to_parquet(
            out, index=False, compression="zstd")
    elif source == "live":
        loaders.load_live(config.LIVE_CSV).to_parquet(
            out, index=False, compression="zstd")
```
to:
```python
    elif source == "kaggle2025":
        _restrict(loaders.load_kaggle(config.KAGGLE_PARQUET)).to_parquet(
            out, index=False, compression="zstd")
    elif source == "live":
        _restrict(loaders.load_live(config.LIVE_CSV)).to_parquet(
            out, index=False, compression="zstd")
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python3 -m pytest tests/test_build.py -v`
Expected: PASS — the two new region tests pass, and the pre-existing `test_build_archive_parquet_streams_the_zip` (now in-box) and schema/aggregate tests still pass.

- [ ] **Step 5: Commit**

```bash
git add velib/build.py tests/test_build.py
git commit -m "feat(build): clip all three explorer sources to the study region"
```

---

## Task 4: Full test run and documentation

**Files:**
- Modify: `velib-explorer/README.md`
- Modify: `docs/broken-bike-detector-build-log.md`

- [ ] **Step 1: Run the whole suite**

Run: `python3 -m pytest -q -k "not raw_inputs"`
Expected: PASS. (The two `test_raw_inputs_that_must_already_exist` config tests are excluded only if the gitignored raw inputs are absent; if they are present on this machine, drop the `-k` filter and expect a full PASS.)

- [ ] **Step 2: Document the study area in the README**

In `velib-explorer/README.md`, add this section immediately after the `## Datasets` table (before `## Metrics`):

```markdown
## Study area

To keep the data manageable, every **Paris** source — the live detector poller
and all three explorer sources — is clipped to a central-Paris bounding box
(roughly arrondissements 1–11: Châtelet, Marais, République, Bastille and the
big rail stations), the densest, highest-traffic part of the network. The box is
`config.REGION` (lat 48.845–48.875, lon 2.320–2.400); set it to `None` to collect
the whole métropole again. **Lyon is never clipped** — it is the detector's
ground-truth validation city.
```

- [ ] **Step 3: Record the ruling in the build log**

Append to `docs/broken-bike-detector-build-log.md`:

```markdown
## 2026-10-01 — restricted collection to a central-Paris study area

Clipped every Paris source to a central-Paris bounding box (`config.REGION`,
lat 48.845–48.875, lon 2.320–2.400, ~arrondissements 1–11) to shrink the data.
The clip lives at the two write-boundaries — `feeds.fetch_snapshot` (detector)
and `build.py` (explorer) — not in the parsers/loaders, so those stay pure and
their unit tests keep testing parsing. **Lyon is explicitly exempt**
(`CityFeed.restrict_to_region = False`): it is the detector's labelled ground
truth, and a Paris box would empty it. Set `REGION = None` to revert.
```

- [ ] **Step 4: Commit**

```bash
git add README.md ../docs/broken-bike-detector-build-log.md
git commit -m "docs: document the central-Paris study area and the ruling"
```

---

## Self-Review notes

- **Spec coverage:** area chosen (central Paris core) → Task 1; applied to the live detector → Task 2; applied to all three explorer sources → Task 3; "manageable data" is the net effect of 2+3; Lyon-must-survive constraint → Task 2 (`restrict_to_region=False`) with a guard test.
- **Type consistency:** `Region.contains`/`Region.clip` defined in Task 1 are the only region API; Task 2 uses `config.REGION.clip(...)` and `config.REGION.contains(...)`; Task 3 uses `config.REGION.clip(...)` via `_restrict`. `CityFeed.restrict_to_region` is added in Task 2 and both `CITIES` entries are updated in the same step.
- **No placeholders:** every code and test block is complete and runnable.
- **Pre-existing failure called out:** `test_raw_inputs_that_must_already_exist` depends on gitignored raw files and is independent of this change (Task 0 Step 2, Task 4 Step 1).
