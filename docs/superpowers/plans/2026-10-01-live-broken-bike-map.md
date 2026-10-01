# Live Broken-Bike Map Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A new live map, focused on the densest Paris hub (Les Halles / Châtelet), that highlights each station by how strongly the detector suspects a broken bike — colour = suspicion likelihood, size = estimated broken count — with a time scrubber to replay the history and a ~60 s auto-refresh.

**Architecture:** All analysis stays in pure, tested functions; the Streamlit page is a thin view. A new `detect.certainty_frame` reuses the existing `rank_stations` blend but keeps it in `[0,1]` as a per-station `likelihood`, adds an integer `broken_estimate` (the positive dock gap), and supports an `as_of` cut-off for the time scrubber. A `config.LIVE_FOCUS` region names the proof-of-concept box. UI helpers load and cache the focus-clipped snapshots, keyed on a file-mtime freshness token so a new poll busts the cache. The page wraps its render in `st.fragment(run_every=60)` for auto-refresh and uses `st.select_slider` for the time scrubber.

**Tech Stack:** Python 3, pandas, pyarrow, Streamlit 1.64 (`st.fragment`, `st.select_slider`), pydeck, pytest. Venv at `velib-explorer/.venv`.

---

## Honesty constraint (applies to every task)

This codebase is deliberate about not overclaiming (see `README.md`: "read the lift over random, never raw precision"). The map communicates a **relative suspicion index**, not a calibrated probability. The methodology must be stated on the page, and the text must say plainly that the likelihood is model-derived and **cannot be validated on Paris** (Vélib' publishes no disabled-bike counts). Do not label it a "probability" without that caveat. The detector must never read `disabled_bikes`/`disabled_docks` — `certainty_frame` inherits that guarantee by building only on `rank_stations`.

## The POC focus box

Chosen data-drivenly as the densest ~1.3 km cluster in the collected network (45 of 292 Paris stations): **Les Halles / Châtelet / Sentier**.

```
min_lat 48.860   max_lat 48.872
min_lon 2.338    max_lon 2.356
```

The poller still collects the whole central-Paris box (`config.REGION`); `LIVE_FOCUS` only narrows what the live map draws.

## Methodology the page must display (verbatim intent)

- **Dock gap** `g = capacity − bikes − free_docks` — docks neither free nor holding a rentable bike, right now. Cannot tell a broken bike from a broken dock.
- **Gap score** `= min(max(g,0) / 6, 1)` (saturates at 6; 6 dead docks is not twice as urgent as 3).
- **Staleness** `s = 1 − exp(−μ·t)` — probability a would-be renter arrived during the idle spell (μ = rentals/hour for this station-hour, t = minutes idle).
- **Likelihood (relative suspicion)** `L = w·gap_score + (1−w)·s`, in `[0,1]`, where `w` is the sidebar "weight on the dock gap". Drives colour. Not a calibrated probability; unvalidated on Paris.
- **Estimated broken bikes at a station** `= max(g, 0)`. Drives circle size. Area total = Σ max(g,0).

---

## File Structure

- `velib-explorer/velib/config.py` — **modify.** Add `LIVE_FOCUS` region constant.
- `velib-explorer/velib/detect.py` — **modify.** Add `CERTAINTY_COLUMNS` and `certainty_frame(...)`.
- `velib-explorer/velib/ui.py` — **modify.** Add `snapshot_mtime`, `_load_focus_data`, cached `load_focus_data`.
- `velib-explorer/pages/7_Live_map.py` — **create.** The thin view (map + scrubber + refresh + methodology).
- `velib-explorer/run_poller.sh` — **modify.** 120 s → 60 s, with a note on the ~1-min feed cadence.
- `velib-explorer/tests/test_config.py` — **modify.** `LIVE_FOCUS` tests.
- `velib-explorer/tests/test_detect.py` — **modify.** `certainty_frame` tests.
- `velib-explorer/tests/test_ui.py` — **modify.** `snapshot_mtime` / `_load_focus_data` tests.
- `velib-explorer/README.md` — **modify.** Document the live map.
- `docs/broken-bike-detector-build-log.md` — **modify.** Record the ruling.

Every command below assumes you are in `velib-explorer/` with the venv active:
`cd velib-explorer && . .venv/bin/activate`.

---

## Task 1: Name the POC focus box in config

**Files:**
- Modify: `velib-explorer/velib/config.py`
- Test: `velib-explorer/tests/test_config.py`

- [ ] **Step 1: Write the failing test**

Append to `tests/test_config.py`:

```python
def test_live_focus_is_a_region_inside_the_study_area():
    f = config.LIVE_FOCUS
    assert isinstance(f, config.Region)
    # Les Halles / Chatelet cluster
    assert bool(f.contains(48.8636, 2.3426))   # Les Halles - Saint-Eustache
    assert not f.contains(48.845, 2.33)         # south edge of the study area
    # the focus box is wholly inside the collection region
    r = config.REGION
    assert r.min_lat <= f.min_lat and f.max_lat <= r.max_lat
    assert r.min_lon <= f.min_lon and f.max_lon <= r.max_lon
```

- [ ] **Step 2: Run it to verify it fails**

Run: `python3 -m pytest tests/test_config.py -k live_focus -v`
Expected: FAIL — `AttributeError: module 'velib.config' has no attribute 'LIVE_FOCUS'`.

- [ ] **Step 3: Implement**

In `velib/config.py`, immediately after the existing `REGION = Region(...)` definition, append:

```python
# Proof-of-concept focus for the live broken-bike map: the Les Halles / Chatelet
# / Sentier cluster, the densest, highest-churn corner of the collected network
# (45 of the ~292 stations). The poller still collects the whole REGION; this
# only narrows what the live map draws. Move the box to relocate the POC.
LIVE_FOCUS = Region("les-halles", min_lat=48.860, max_lat=48.872,
                    min_lon=2.338, max_lon=2.356)
```

- [ ] **Step 4: Run it to verify it passes**

Run: `python3 -m pytest tests/test_config.py -k live_focus -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add velib/config.py tests/test_config.py
git commit -m "feat(config): name the Les Halles live-map focus box"
```

---

## Task 2: `detect.certainty_frame` — per-station likelihood, count, and time cut-off

**Files:**
- Modify: `velib-explorer/velib/detect.py`
- Test: `velib-explorer/tests/test_detect.py`

The existing `rank_stations` already computes `gap`, `gap_score`, `staleness`, and `score` per station and forbids reading the disabled labels. `certainty_frame` wraps it with `min_bikes=0` (so **every** station in view is plotted), derives a `[0,1]` `likelihood` and an integer `broken_estimate`, and supports an `as_of` timestamp cut-off for the scrubber.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_detect.py` (it already imports `detect`, `feeds`, `rentals`, `pandas as pd`, `pytest`, and defines `snap`, `frame`, `T0`):

`tests/test_detect.py` already imports `timedelta` (top of file). Append:

```python
def _series_snaps():
    # one station, gap grows over time: offset 0 gap=5, offset 30 gap=9
    return frame([
        snap(0, bikes=5, docks=10, capacity=20, station="1"),
        snap(30, bikes=1, docks=10, capacity=20, station="1"),
    ])


def test_certainty_frame_has_likelihood_and_broken_estimate():
    snaps = frame([snap(0, bikes=4, docks=10, capacity=20, station="1")])
    events = rentals.infer_events(snaps)
    cf = detect.certainty_frame(snaps, events, {}, weight_gap=1.0)
    assert set(["likelihood", "broken_estimate"]).issubset(cf.columns)
    row = cf.iloc[0]
    # gap = 20 - 4 - 10 = 6 -> gap_score saturates at 1.0 -> likelihood 1.0 (w=1)
    assert row["likelihood"] == pytest.approx(1.0)
    assert row["broken_estimate"] == 6
    assert 0.0 <= cf["likelihood"].min() and cf["likelihood"].max() <= 1.0


def test_certainty_frame_includes_every_station_even_with_zero_bikes():
    snaps = frame([snap(0, bikes=0, docks=18, capacity=20, station="empty")])
    cf = detect.certainty_frame(snaps, rentals.infer_events(snaps), {})
    assert "empty" in set(cf["station_id"]), "min_bikes=0: all stations are plotted"


def test_certainty_frame_likelihood_follows_the_weight():
    # a station with both a gap and demand-driven staleness
    snaps = frame([snap(0, bikes=3, docks=10, capacity=20, station="1"),
                   snap(120, bikes=3, docks=10, capacity=20, station="1")])
    events = rentals.infer_events(snaps)
    rates = {("1", 8): 12.0}
    gap_only = detect.certainty_frame(snaps, events, rates, weight_gap=1.0).iloc[0]
    stale_only = detect.certainty_frame(snaps, events, rates, weight_gap=0.0).iloc[0]
    assert gap_only["likelihood"] == pytest.approx(gap_only["gap_score"])
    assert stale_only["likelihood"] == pytest.approx(stale_only["staleness"])


def test_certainty_frame_as_of_uses_only_earlier_state():
    snaps = _series_snaps()
    events = rentals.infer_events(snaps)
    early = detect.certainty_frame(snaps, events, {}, as_of=T0).iloc[0]
    late = detect.certainty_frame(snaps, events, {},
                                  as_of=T0 + timedelta(minutes=30)).iloc[0]
    assert early["broken_estimate"] == 5   # gap at offset 0
    assert late["broken_estimate"] == 9    # gap at offset 30


def test_certainty_frame_empty_input_has_the_columns():
    cf = detect.certainty_frame(frame([]), rentals.infer_events(frame([])), {})
    assert list(cf.columns) == list(detect.CERTAINTY_COLUMNS)
    assert cf.empty
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python3 -m pytest tests/test_detect.py -k certainty -v`
Expected: FAIL — `AttributeError: module 'velib.detect' has no attribute 'certainty_frame'`.

- [ ] **Step 3: Implement**

In `velib/detect.py`, after the `RANKING_COLUMNS` definition add:

```python
CERTAINTY_COLUMNS = RANKING_COLUMNS + ("likelihood", "broken_estimate")
```

At the end of `velib/detect.py`, append:

```python
def certainty_frame(snapshots, events, rates, weight_gap=DEFAULT_WEIGHT_GAP,
                    as_of=None):
    """
    Per-station suspicion for the live map: EVERY station (min_bikes=0), each
    with a [0,1] `likelihood` and an integer `broken_estimate`.

    likelihood = weight_gap * gap_score + (1 - weight_gap) * staleness. This is
    the same blend rank_stations multiplies by suspect_bikes for its urgency
    score, but kept in [0,1] here so it can drive colour intensity directly. It
    is a RELATIVE suspicion index, not a calibrated probability, and — Paris
    publishing no disabled counts — cannot be validated there.

    broken_estimate = max(dock gap, 0): docks that are neither free nor holding a
    rentable bike. It cannot tell a broken bike from a broken dock.

    as_of: if given, only snapshots at or before it (and events ending at or
    before it) are used, so the caller can scrub back through time. `rates` are
    passed through unchanged — estimated once over the whole window — because the
    time-varying signal is the gap and the idle spell, which as_of does move;
    re-estimating the slow, weak demand rate per frame is not worth the cost.

    Builds only on rank_stations, so it inherits the guarantee that no disabled
    label is ever read.
    """
    if as_of is not None and not snapshots.empty:
        snapshots = snapshots[snapshots["ts"] <= as_of]
        if not events.empty:
            events = events[events["t_end"] <= as_of]
    ranked = rank_stations(snapshots, events, rates,
                           weight_gap=weight_gap, min_bikes=0)
    if ranked.empty:
        return ranked.reindex(columns=list(CERTAINTY_COLUMNS))
    ranked = ranked.copy()
    ranked["likelihood"] = (
        weight_gap * ranked["gap_score"]
        + (1.0 - weight_gap) * ranked["staleness"]
    ).clip(0.0, 1.0).astype(float)
    ranked["broken_estimate"] = (ranked["gap"].astype("Float64").fillna(0)
                                 .clip(lower=0).astype(int))
    return ranked[list(CERTAINTY_COLUMNS)]
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python3 -m pytest tests/test_detect.py -k certainty -v`
Expected: PASS (5 tests).

- [ ] **Step 5: Run the whole detect suite (the disabled-label guard lives here)**

Run: `python3 -m pytest tests/test_detect.py -q`
Expected: PASS — including `test_ranking_never_reads_the_disabled_labels`, which still protects `certainty_frame` because it builds only on `rank_stations`.

- [ ] **Step 6: Commit**

```bash
git add velib/detect.py tests/test_detect.py
git commit -m "feat(detector): certainty_frame — per-station likelihood, broken count, time cut-off"
```

---

## Task 3: UI loaders — focus-clipped data with a freshness token

**Files:**
- Modify: `velib-explorer/velib/ui.py`
- Test: `velib-explorer/tests/test_ui.py`

`snapshot_mtime` is the cache-busting freshness token (newest snapshot-file mtime). `_load_focus_data` is the pure, testable body; `load_focus_data` is its cached wrapper keyed on `(city, focus, freshness)` so a new poll reloads automatically.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_ui.py`:

```python
import pandas as pd

from velib import feeds, poller, ui


def _snap_row(ts, station_id, lat, lon):
    return {
        "ts": pd.Timestamp(ts), "city": "paris", "station_id": station_id,
        "station_name": f"S{station_id}", "lat": lat, "lon": lon,
        "capacity": 20, "mechanical": 5, "ebike": 0, "bikes": 5, "docks_free": 10,
        "disabled_bikes": None, "disabled_docks": None,
        "is_installed": True, "is_renting": True, "is_returning": True,
        "last_reported": pd.Timestamp(ts),
    }


def test_snapshot_mtime_is_zero_for_a_missing_city(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    assert ui.snapshot_mtime("paris") == 0.0


def test_snapshot_mtime_reflects_written_files(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    frame = pd.DataFrame([_snap_row("2026-10-01T08:00Z", "1", 48.863, 2.343)],
                         columns=list(feeds.SNAPSHOT_COLUMNS))
    poller.append_snapshot(frame)
    assert ui.snapshot_mtime("paris") > 0.0


def test_load_focus_data_clips_to_the_box(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    frame = pd.DataFrame([
        _snap_row("2026-10-01T08:00Z", "inside", 48.8636, 2.3426),   # Les Halles
        _snap_row("2026-10-01T08:00Z", "outside", 48.847, 2.33),     # south, out
    ], columns=list(feeds.SNAPSHOT_COLUMNS))
    poller.append_snapshot(frame)
    focus = (48.860, 48.872, 2.338, 2.356)
    snaps, events, rates = ui._load_focus_data("paris", focus)
    assert set(snaps["station_id"]) == {"inside"}
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python3 -m pytest tests/test_ui.py -k "focus or mtime" -v`
Expected: FAIL — `AttributeError: module 'velib.ui' has no attribute 'snapshot_mtime'` (and `_load_focus_data`).

- [ ] **Step 3: Implement**

In `velib/ui.py`, append:

```python
def snapshot_mtime(city):
    """Freshness token: the newest snapshot-file mtime for a city, or 0.0.

    Passed into load_focus_data as a cache key so that a new poll (a rewritten
    day file) invalidates the cached load without any manual cache clearing.
    """
    from velib import poller
    directory = poller.SNAPSHOT_DIR / city
    if not directory.is_dir():
        return 0.0
    return max((f.stat().st_mtime for f in directory.glob("*.parquet")),
               default=0.0)


def _load_focus_data(city, focus):
    """Snapshots clipped to the focus box, plus inferred events and demand rates.

    `focus` is a (min_lat, max_lat, min_lon, max_lon) tuple. Inferring events and
    rates on the clipped subset (not the whole city) keeps the live map cheap
    enough to recompute on every scrub and refresh.
    """
    from velib import config, demand, poller, rentals
    snapshots = poller.load_snapshots(city)
    if not snapshots.empty:
        region = config.Region("focus", *focus)
        snapshots = region.clip(snapshots).reset_index(drop=True)
    if snapshots.empty:
        return snapshots, rentals.infer_events(snapshots), {}
    events = rentals.infer_events(snapshots)
    rates = demand.rate_lookup(demand.estimate_rates(events))
    return snapshots, events, rates


@st.cache_data(show_spinner=False)
def load_focus_data(city, focus, freshness):
    """Cached wrapper. `freshness` (snapshot_mtime) is part of the cache key, so
    a new poll reloads; it is otherwise unused inside."""
    return _load_focus_data(city, focus)
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python3 -m pytest tests/test_ui.py -k "focus or mtime" -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add velib/ui.py tests/test_ui.py
git commit -m "feat(ui): focus-clipped snapshot loader with an mtime freshness token"
```

---

## Task 4: The live map page

**Files:**
- Create: `velib-explorer/pages/7_Live_map.py`

No unit test (Streamlit pages are driven by the runtime; all logic under test lives in Tasks 1–3). Verification is `python3 -c "import ast; ast.parse(open('pages/7_Live_map.py').read())"` plus the manual run in Task 5.

- [ ] **Step 1: Create the page**

Write `velib-explorer/pages/7_Live_map.py`:

```python
"""Live broken-bike map — a focused proof of concept.

Highlights every station in the Les Halles / Chatelet focus box by how strongly
the detector suspects a broken bike (colour) and how many look broken (size),
with a time scrubber to replay the history and a ~60 s auto-refresh. The
likelihood is a relative suspicion index, not a calibrated probability, and
cannot be validated on Paris — see the methodology panel.
"""

import sys
from pathlib import Path

import pydeck as pdk
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from velib import config, detect, ui  # noqa: E402

REFRESH_SECONDS = 60   # the Velib GBFS feed refreshes about once a minute
CITY = "paris"         # the focus box is in Paris; Lyon has no stations here

st.set_page_config(page_title="Live map", page_icon="📍", layout="wide")
st.title("Live broken-bike map — Les Halles")

if CITY not in ui.snapshot_cities():
    st.error("No Paris snapshots collected yet. Start the poller:\n\n"
             "`cd velib-explorer && ./run_poller.sh &`")
    st.stop()

weight_gap = st.sidebar.slider(
    "Weight on the dock gap (vs Kaspi staleness)", 0.0, 1.0, 0.5, 0.05,
    key="live_weight")
follow_live = st.sidebar.checkbox("Follow live (latest poll)", value=True,
                                  key="live_follow")
st.sidebar.caption(
    f"Auto-refreshes every {REFRESH_SECONDS}s. The feed itself only updates "
    "about once a minute, so that is as fresh as the data gets.")

FOCUS = (config.LIVE_FOCUS.min_lat, config.LIVE_FOCUS.max_lat,
         config.LIVE_FOCUS.min_lon, config.LIVE_FOCUS.max_lon)


@st.fragment(run_every=REFRESH_SECONDS)
def render_live():
    snaps, events, rates = ui.load_focus_data(CITY, FOCUS, ui.snapshot_mtime(CITY))
    if snaps.empty:
        st.info("No stations in the focus box yet.")
        return

    times = sorted(snaps["ts"].unique())
    if follow_live or len(times) == 1:
        as_of = times[-1]
    else:
        as_of = st.select_slider(
            "Time", options=times, value=times[-1],
            format_func=lambda t: pd.Timestamp(t).strftime("%d %b %H:%M"),
            key="live_time")

    cf = detect.certainty_frame(snaps, events, rates,
                                weight_gap=weight_gap, as_of=as_of)
    cf = cf.dropna(subset=["lat", "lon"]).copy()
    if cf.empty:
        st.info("Nothing to show at this time.")
        return

    total_broken = int(cf["broken_estimate"].sum())
    worst = cf.iloc[0]
    cols = st.columns(4)
    cols[0].metric("Stations in view", f"{len(cf)}")
    cols[1].metric("Estimated broken bikes", f"{total_broken}")
    cols[2].metric("Most-suspect station",
                   f"{worst['likelihood']:.0%}", worst["station_name"],
                   delta_color="off")
    cols[3].metric("As of", pd.Timestamp(as_of).strftime("%d %b %H:%M"))

    # Colour: faint green (unsuspicious) -> hot red (suspect), by likelihood.
    # Size: the estimated broken count, so a big red dot = many likely-broken bikes.
    share = cf["likelihood"].clip(0.0, 1.0)
    cf["r"] = (255 * share).astype(int)
    cf["g"] = (180 * (1 - share)).astype(int)
    cf["b"] = 70
    cf["a"] = (40 + 180 * share).astype(int)
    cf["radius"] = 40 + 45 * cf["broken_estimate"].clip(upper=8)
    cf["pct"] = (share * 100).round(0).astype(int)

    st.pydeck_chart(pdk.Deck(
        layers=[pdk.Layer(
            "ScatterplotLayer", data=cf, get_position="[lon, lat]",
            get_fill_color="[r, g, b, a]", get_radius="radius",
            pickable=True, radius_min_pixels=5, radius_max_pixels=60)],
        initial_view_state=pdk.ViewState(
            latitude=float(cf["lat"].mean()), longitude=float(cf["lon"].mean()),
            zoom=14, pitch=0),
        tooltip={"text": "{station_name}\nsuspicion {pct}%\n"
                         "~{broken_estimate} likely broken\n"
                         "{bikes} bikes / {capacity} docks"},
        map_style=None))


render_live()

with st.expander("How this is calculated"):
    st.markdown(
        "- **Dock gap** `g = capacity − bikes − free docks` — docks neither free "
        "nor holding a rentable bike, right now. It cannot tell a broken bike "
        "from a broken dock.\n"
        "- **Gap score** `= min(max(g,0) / 6, 1)` — saturates at 6; six dead "
        "docks is not twice as urgent as three.\n"
        "- **Staleness** `s = 1 − exp(−μ·t)` — the probability a would-be renter "
        "arrived during the station's no-rental spell (μ = rentals/hour for this "
        "station-hour, t = minutes idle).\n"
        "- **Likelihood (colour)** `L = w·gap_score + (1−w)·s`, where `w` is the "
        "sidebar weight. A **relative suspicion index in [0,1], not a calibrated "
        "probability** — and because Vélib' publishes no disabled-bike counts it "
        "**cannot be validated on Paris**. The Broken-bikes page scores the "
        "method on Lyon, the only city with ground-truth labels.\n"
        "- **Estimated broken bikes (size, and the area total)** `= max(g, 0)`.")

st.caption("Focus box: Les Halles / Châtelet / Sentier — the densest hub in the "
           "collected network. The poller still collects all of central Paris; "
           "this view is a proof of concept on one area.")
```

- [ ] **Step 2: Fix the missing `pandas` import**

The page references `pd.Timestamp`. Add `import pandas as pd` to the import block (with the other third-party imports, before the `from velib import ...` line):

```python
import pandas as pd
import pydeck as pdk
import streamlit as st
```

- [ ] **Step 3: Syntax-check the page**

Run: `python3 -c "import ast; ast.parse(open('pages/7_Live_map.py').read()); print('ok')"`
Expected: `ok`.

- [ ] **Step 4: Commit**

```bash
git add pages/7_Live_map.py
git commit -m "feat(ui): live broken-bike map with time scrubber and auto-refresh"
```

---

## Task 5: Faster polling, manual verification, and docs

**Files:**
- Modify: `velib-explorer/run_poller.sh`
- Modify: `velib-explorer/README.md`
- Modify: `docs/broken-bike-detector-build-log.md`

- [ ] **Step 1: Poll every 60 s**

In `velib-explorer/run_poller.sh`, change the interval and its comment. Replace:

```bash
# Polls Paris and Lyon every 2 minutes into data/snapshots/<city>/<date>.parquet.
# Stop with:  kill $(cat poller.pid)
cd "$(dirname "$0")"
echo $$ > poller.pid
exec python3 -m velib.poller --interval 120 >> poller.log 2>&1
```

with:

```bash
# Polls Paris and Lyon every 60s into data/snapshots/<city>/<date>.parquet.
# 60s is as fast as is useful: the GBFS feed refreshes about once a minute and
# the snapshot timestamp is minute-truncated, so sub-minute polls just dedupe.
# Stop with:  kill $(cat poller.pid)
cd "$(dirname "$0")"
echo $$ > poller.pid
exec python3 -m velib.poller --interval 60 >> poller.log 2>&1
```

- [ ] **Step 2: Run the whole suite**

Run: `python3 -m pytest -q -k "not raw_inputs"`
Expected: PASS. (The `test_raw_inputs_that_must_already_exist` failure is pre-existing — it needs gitignored raw data files absent on this machine. Drop the `-k` filter only if those files are present.)

- [ ] **Step 3: Manual smoke of the live page**

With the poller running and the app up (Task-independent; see README), open the app and select **Live map** in the sidebar. Confirm: the Les Halles dots render; the metrics row shows a station count, an estimated-broken total, and an "As of" time; unticking **Follow live** reveals the **Time** scrubber and moving it changes the map; the **How this is calculated** panel is present. If the app is not running:

```bash
nohup streamlit run app.py --server.headless true --server.port 8501 > streamlit.log 2>&1 & disown
sleep 6 && curl -s -o /dev/null -w "HTTP %{http_code}\n" http://localhost:8501/
```
Expected: `HTTP 200`.

- [ ] **Step 4: Document the live map in the README**

In `velib-explorer/README.md`, inside the `## Broken-bike detector` section, after the paragraph that starts "Validated on Lyon", add:

```markdown
### Live map (Les Halles proof of concept)

The **Live map** page highlights every station in the densest hub — Les Halles /
Châtelet — by how strongly the detector suspects a broken bike: colour is the
likelihood `w·gap_score + (1−w)·staleness` (a **relative suspicion index in
[0,1], not a calibrated probability**, and unverifiable on Paris), and circle
size is the estimated broken count `max(dock gap, 0)`. A scrubber replays the
collected history; the page auto-refreshes every 60 s, which is as fresh as the
once-a-minute GBFS feed gets. The focus box is `config.LIVE_FOCUS`.
```

- [ ] **Step 5: Record the ruling in the build log**

Append to `docs/broken-bike-detector-build-log.md`:

```markdown
## 2026-10-01 — live map, time scrubber, 60 s polling

Added a `pages/7_Live_map.py` proof of concept over the Les Halles / Châtelet
cluster (`config.LIVE_FOCUS`, 45 stations — the densest corner of the collected
network). Colour encodes a `[0,1]` likelihood `w·gap_score + (1−w)·staleness`
(`detect.certainty_frame`), size encodes `max(dock gap, 0)` as the estimated
broken count. The likelihood is stated on the page as a relative suspicion
index, **not** a calibrated probability, and unverifiable on Paris — the Lyon
validation remains the only honest score. `certainty_frame` builds only on
`rank_stations`, so the disabled-label prohibition still holds. The scrubber
uses an `as_of` cut-off; auto-refresh is `st.fragment(run_every=60)` with an
mtime freshness token (`ui.snapshot_mtime`). Poller cadence raised 120 s → 60 s
— the feed refreshes ~1/min and timestamps are minute-truncated, so that is the
fastest useful rate.
```

- [ ] **Step 6: Commit**

```bash
git add run_poller.sh README.md ../docs/broken-bike-detector-build-log.md
git commit -m "feat(poller): 60s cadence; docs: live map and the ruling"
```

---

## Self-Review notes

- **Spec coverage:** highlight by increasing certainty → `likelihood` colour (Tasks 2, 4); how many broken → `broken_estimate` size + area total (Tasks 2, 4); focus one area for POC → `LIVE_FOCUS` Les Halles (Tasks 1, 4); state the methodology → the page's "How this is calculated" panel and README (Tasks 4, 5); timescroll → `as_of` + `st.select_slider` (Tasks 2, 4); auto-refresh + "pull more often" → `st.fragment(run_every=60)`, freshness token, 60 s poller with the feed-cadence explanation (Tasks 3, 4, 5).
- **Honesty:** "relative suspicion index, not a calibrated probability, unverifiable on Paris" appears on the page, in the README, and in the build log; `certainty_frame` cannot read disabled labels because it only calls `rank_stations` (guarded by `test_ranking_never_reads_the_disabled_labels`, re-run in Task 2 Step 5).
- **Type consistency:** `detect.CERTAINTY_COLUMNS` (Task 2) is referenced by the empty-frame test and `certainty_frame`; `certainty_frame(snapshots, events, rates, weight_gap=, as_of=)` is called identically in the page. `ui.load_focus_data(city, focus, freshness)` with `focus` a `(min_lat,max_lat,min_lon,max_lon)` tuple matches the page's `FOCUS` and `_load_focus_data`'s `config.Region("focus", *focus)`. `ui.snapshot_mtime(city)` is used as the freshness arg.
- **No placeholders:** every code/test block is complete. The only non-code step is the manual smoke (Task 5 Step 3), which has explicit expected output.
- **Pre-existing failure** (`test_raw_inputs_that_must_already_exist`) called out in Task 5 Step 2, unchanged by this work.
```
