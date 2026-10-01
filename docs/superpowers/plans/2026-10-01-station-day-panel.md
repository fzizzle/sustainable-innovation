# Station Day Panel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Clicking a station on the live map opens a panel under the map, above the methodology, showing the history of that station's docks for the day; and the time scrubber becomes visible on the page.

**Architecture:** A new pure module, `velib/history.py`, reduces the snapshots and inferred events to one station's day (dock states per poll; rentals and returns per ten minutes). `velib/ui.py` draws that as a themed two-row Plotly figure and a header. The live-map view makes the pydeck layer selectable (`on_select="rerun"`), reads the selection Streamlit keeps in session state, and renders the panel at the end of the auto-refreshing fragment — which is what puts it above the methodology expander.

**Tech Stack:** Python 3.14, Streamlit 1.64, Plotly 7.1, pydeck 0.9, pandas 3.0, pytest 9.

**Status (2026-10-01):** Implemented in the working tree on top of `4dbecf6` plus the uncommitted theme work, and verified (`1 failed, 264 passed`, the failure being the known raw-data test). Committed 2026-10-01. Do not re-apply.

**Amended (2026-10-01):** after seeing the stacked chart of Tasks 1–3, the user asked for the history *per dock*. Offered the choice, they picked a dock-slot strip built from the counts over investigating a private per-dock API. **Task 5** at the end replaces the stacked chart with that strip; where it disagrees with Tasks 2–3, Task 5 wins.

---

## What "each dock" can and cannot mean

The request was for the history of each dock. The Vélib' GBFS feed does not identify docks: per station it publishes how many docks hold a rentable mechanical bike, how many an electric one, how many are free, and the capacity. There is no dock id and no bike id anywhere in it.

So the panel shows the station's docks as a whole. At every poll each dock is in exactly one of four states — mechanical bike, electric bike, free, or unaccounted (`capacity − bikes − free`, the same quantity the tooltip names) — and the chart stacks the four so its top edge is the capacity. A dock that stays unaccounted all day shows as a band that never closes, which is the thing a mechanic is looking for. The panel says this limit in its own caption.

## Design

- **Where:** inside `render_live()`, after the map row and its caption, so it sits above "How this is calculated" and refreshes with the map.
- **Opening and closing:** click a station to open; click it again, or empty map, to close. That is deck.gl's own single-object selection, kept by Streamlit under the map's key, so it survives the 60-second refresh and needs no extra state. The clicked station gets an accent-coloured ring.
- **Header:** station name in the display face; a mono status line (the tooltip's status and colour, capacity, the window covered, number of polls); six figures — mechanical, electric, free, unaccounted now; rentals and returns seen today.
- **Chart, top:** stacked step areas. Mechanical = `ok`, electric = `note`, unaccounted = `caution`, free = a faint `muted`. Step-shaped because a count holds until the next poll.
- **Chart, bottom:** rentals up in the accent colour, returns down in the "past" colour, per ten minutes, on the same time axis.
- **Honesty:** the caption states the per-station limit, that rentals are a floor, and how many poll intervals were set aside as ambiguous.
- **Scrubber:** the user could not find it — it only appeared after unticking a sidebar checkbox. It moves onto the page above the map: a **Follow live** toggle beside an always-visible slider, disabled while following and labelled with how to enable it. Same widget keys and URL binding as before, so existing links keep working.
- **Day boundary:** UTC, like every other time on the page.

## Before you start

- All commands run from `velib-explorer/` with the venv active.
- This builds on the selectable-themes work (`ui.theme()`, `ui.rgba()`, `themes.STYLESHEET`); see `2026-10-01-selectable-themes.md`.
- Restart Streamlit after changing `velib/*.py`; stop it by PID, not `pkill -f`.

## File structure

| File | Change | Responsibility |
|---|---|---|
| `velib/history.py` | create | One station's day: `dock_history()`, `activity()`. Pure. |
| `tests/test_history.py` | create | Tests for the above |
| `velib/ui.py` | modify | `station_day_figure()`, `station_day_header_html()` |
| `velib/themes.py` | modify | `.vday-*` and `.vstats` rules in the shared stylesheet |
| `views/7_Live_map.py` | modify | Selectable layer, the panel, the on-page time control |
| `tests/test_ui.py` | modify | Figure and header tests |
| `README.md` | modify | Describe the panel and the time control |

---

### Task 1: One station's day

**Files:**
- Create: `velib/history.py`
- Test: `tests/test_history.py`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_history.py`:

```python
"""One station's day: where its docks were, and what moved."""

from datetime import datetime, timedelta, timezone

import pandas as pd

from velib import feeds, history, rentals

T0 = datetime(2026, 10, 1, 8, 0, tzinfo=timezone.utc)


def snap(offset_min, mechanical, ebike, docks, station="1", capacity=20,
         renting=True):
    ts = pd.Timestamp(T0 + timedelta(minutes=offset_min))
    return {
        "ts": ts, "city": "paris", "station_id": station, "station_name": "S",
        "lat": 48.86, "lon": 2.34, "capacity": capacity,
        "mechanical": mechanical, "ebike": ebike, "bikes": mechanical + ebike,
        "docks_free": docks, "disabled_bikes": None, "disabled_docks": None,
        "is_installed": True, "is_renting": renting, "is_returning": True,
        "last_reported": ts,
    }


def frame(rows):
    return pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))


def test_every_dock_is_in_exactly_one_state_at_every_poll():
    """20 docks = 9 mechanical + 4 electric + 5 free + 2 the feed does not
    account for. The four states must add up to the capacity."""
    docks = history.dock_history(frame([snap(0, 9, 4, 5), snap(1, 8, 4, 6)]),
                                 "1", T0 + timedelta(minutes=5))
    assert list(docks.columns) == list(history.DOCK_COLUMNS)
    first = docks.iloc[0]
    assert (first["mechanical"], first["ebike"], first["free"],
            first["unaccounted"]) == (9, 4, 5, 2)
    states = docks[["mechanical", "ebike", "free", "unaccounted"]].sum(axis=1)
    assert (states == docks["capacity"]).all()


def test_dock_history_is_one_station_one_utc_day_up_to_the_moment_asked():
    late = 15 * 60 + 59                                           # 23:59 UTC
    snaps = frame([
        snap(0, 9, 4, 5), snap(1, 8, 4, 6), snap(2, 7, 4, 7),
        snap(0, 1, 1, 18, station="2"),
        snap(late, 6, 4, 8), snap(late + 2, 5, 4, 9),             # 00:01 next day
    ])
    docks = history.dock_history(snaps, "1", T0 + timedelta(minutes=1))
    assert docks["ts"].tolist() == [pd.Timestamp(T0),
                                    pd.Timestamp(T0 + timedelta(minutes=1))]
    next_day = history.dock_history(snaps, "1", T0 + timedelta(days=1))
    assert len(next_day) == 1 and next_day.iloc[0]["mechanical"] == 5


def test_dock_history_never_reports_negative_unaccounted_docks():
    """The feed sometimes reports more bikes + free docks than capacity."""
    docks = history.dock_history(frame([snap(0, 12, 4, 6)]), "1", T0)
    assert docks.iloc[0]["unaccounted"] == 0


def test_dock_history_puts_every_bike_somewhere_when_the_split_is_missing():
    row = snap(0, 9, 4, 5)
    row["mechanical"] = row["ebike"] = None
    docks = history.dock_history(frame([row]), "1", T0)
    assert docks.iloc[0]["mechanical"] + docks.iloc[0]["ebike"] == 13


def test_dock_history_of_an_unknown_station_is_empty():
    docks = history.dock_history(frame([snap(0, 9, 4, 5)]), "nope", T0)
    assert docks.empty and list(docks.columns) == list(history.DOCK_COLUMNS)
    assert history.dock_history(frame([]), "1", T0).empty


def test_activity_buckets_the_days_rentals_and_returns():
    events = rentals.infer_events(frame([
        snap(0, 9, 4, 5), snap(1, 8, 4, 6), snap(2, 6, 4, 8),     # 1 + 2 rentals
        snap(12, 7, 4, 7),                                         # 1 return
        snap(13, 7, 3, 8),                                         # 1 rental
        snap(1, 1, 1, 18, station="2"), snap(2, 0, 1, 19, station="2"),
    ]))
    moves = history.activity(events, "1", T0 + timedelta(minutes=30), freq="10min")
    assert list(moves.columns) == list(history.ACTIVITY_COLUMNS)
    assert moves["bucket"].tolist() == [pd.Timestamp(T0),
                                        pd.Timestamp(T0 + timedelta(minutes=10))]
    assert moves["rentals"].tolist() == [3, 1]
    assert moves["returns"].tolist() == [0, 1]
    assert moves["uncounted"].tolist() == [0, 0]


def test_activity_counts_the_intervals_it_could_not_use():
    """A van's interval moves no rentals, but the panel should say that an
    interval was set aside rather than silently show a quiet ten minutes."""
    events = rentals.infer_events(frame([
        snap(0, 12, 0, 8), snap(1, 4, 0, 14),                      # van: 8 bikes, 6 docks
        snap(2, 3, 0, 15)]))
    moves = history.activity(events, "1", T0 + timedelta(minutes=5))
    assert moves["rentals"].tolist() == [1]
    assert moves["uncounted"].tolist() == [1]


def test_activity_stops_at_the_moment_asked_and_starts_at_midnight():
    events = rentals.infer_events(frame([
        snap(0, 9, 4, 5), snap(1, 8, 4, 6), snap(20, 7, 4, 7)]))
    moves = history.activity(events, "1", T0 + timedelta(minutes=5))
    assert moves["rentals"].sum() == 1
    assert history.activity(events, "1", T0 + timedelta(days=1)).empty
    assert history.activity(rentals.infer_events(frame([])), "1", T0).empty
```

- [ ] **Step 2: Run them to verify they fail**

Run: `python -m pytest tests/test_history.py -q`
Expected: collection error — `ImportError: cannot import name 'history' from 'velib'`.

- [ ] **Step 3: Create `velib/history.py`**

```python
"""
One station's day, from the minute-by-minute snapshots: where its docks were,
and what moved.

The feed publishes counts per station, never per dock — how many docks hold a
rentable bike (mechanical or electric), how many are free, and the station's
capacity. So a dock's history here is the history of the station's docks as a
whole: at every poll each dock is in exactly one of four states, and the fourth,
"unaccounted", is whatever the other three leave over. Which dock held which
bike is not something the feed can tell anyone.
"""

import pandas as pd

from velib import rentals

DOCK_COLUMNS = ("ts", "mechanical", "ebike", "free", "unaccounted", "capacity",
                "is_renting")
ACTIVITY_COLUMNS = ("bucket", "rentals", "returns", "uncounted")


def _day_start(as_of):
    return pd.Timestamp(as_of).normalize()


def dock_history(snapshots, station_id, as_of):
    """
    The state of one station's docks at every poll of as_of's UTC day, up to
    as_of. mechanical + ebike + free + unaccounted is the capacity, except where
    the feed reports more bikes and free docks than it has docks; there
    unaccounted is 0 rather than negative.
    """
    if snapshots.empty:
        return pd.DataFrame(columns=list(DOCK_COLUMNS))
    as_of = pd.Timestamp(as_of)
    day = snapshots[(snapshots["station_id"] == station_id)
                    & (snapshots["ts"] >= _day_start(as_of))
                    & (snapshots["ts"] <= as_of)].sort_values("ts")
    bikes = day["bikes"].astype("Float64").fillna(0)
    # The split is occasionally missing; the total is not. Whatever is not known
    # to be electric is drawn as mechanical, so every bike is still on the chart.
    ebike = day["ebike"].astype("Float64").fillna(0).clip(upper=bikes)
    free = day["docks_free"].astype("Float64").fillna(0)
    capacity = day["capacity"].astype("Float64")
    out = pd.DataFrame({
        "ts": day["ts"],
        "mechanical": bikes - ebike,
        "ebike": ebike,
        "free": free,
        "unaccounted": (capacity - bikes - free).clip(lower=0).fillna(0),
        "capacity": capacity,
        "is_renting": day["is_renting"].astype(bool),
    })
    for column in ("mechanical", "ebike", "free", "unaccounted"):
        out[column] = out[column].astype(int)
    return out[list(DOCK_COLUMNS)].reset_index(drop=True)


def activity(events, station_id, as_of, freq="10min"):
    """
    One station's rentals and returns per time bucket on as_of's UTC day, up to
    as_of, plus how many intervals in the bucket could not be used (a van, a
    capacity change, a station that stopped renting). Buckets with no interval
    at all are absent. Like rentals.rentals_on_day, this is a floor: a rental and
    a return inside one poll interval cancel out.
    """
    if events.empty:
        return pd.DataFrame(columns=list(ACTIVITY_COLUMNS))
    as_of = pd.Timestamp(as_of)
    day = events[(events["station_id"] == station_id)
                 & (events["t_end"] > _day_start(as_of))
                 & (events["t_end"] <= as_of)]
    if day.empty:
        return pd.DataFrame(columns=list(ACTIVITY_COLUMNS))
    grouped = day.assign(
        bucket=day["t_end"].dt.floor(freq),
        uncounted=(day["kind"] != rentals.KIND_CLEAN).astype(int),
    ).groupby("bucket")
    out = grouped[["rentals", "returns", "uncounted"]].sum().astype(int)
    return out.reset_index()[list(ACTIVITY_COLUMNS)]
```

- [ ] **Step 4: Run the tests**

Run: `python -m pytest tests/test_history.py -q`
Expected: `8 passed`.

- [ ] **Step 5: Commit**

```bash
git add velib/history.py tests/test_history.py
git commit -m "feat(history): one station's day — dock states per poll, moves per ten minutes"
```

---

### Task 2: The figure and the header

**Files:**
- Modify: `velib/ui.py`, `velib/themes.py`
- Test: `tests/test_ui.py`

- [ ] **Step 1: Write the failing tests**

```diff
--- a/tests/test_ui.py	2026-10-01 14:45:39.277443603 +0200
+++ b/tests/test_ui.py	2026-10-01 14:51:53.346978100 +0200
@@ -314,3 +314,54 @@
     html = ui.live_tooltip_html(_tip_row(flags="not_renting", is_flagged=False))
     assert ">37</td>" in html
     assert html.index("rentals seen") < html.index('<div style="display:none">')
+
+
+def _station_day():
+    from velib import history
+    docks = pd.DataFrame({
+        "ts": pd.to_datetime(["2026-10-01T08:00Z", "2026-10-01T08:01Z"]),
+        "mechanical": [9, 8], "ebike": [4, 4], "free": [5, 6],
+        "unaccounted": [2, 2], "capacity": [20, 20], "is_renting": [True, True],
+    }, columns=list(history.DOCK_COLUMNS))
+    moves = pd.DataFrame({
+        "bucket": pd.to_datetime(["2026-10-01T08:00Z"]),
+        "rentals": [3], "returns": [2], "uncounted": [0],
+    }, columns=list(history.ACTIVITY_COLUMNS))
+    return docks, moves
+
+
+def test_station_day_chart_stacks_every_dock_up_to_the_capacity():
+    fig = ui.station_day_figure(*_station_day())
+    stacked = [trace for trace in fig.data if trace.type == "scatter"]
+    assert [trace.name for trace in stacked] == [
+        "Mechanical bikes", "Electric bikes", "Unaccounted", "Free docks"]
+    assert [sum(trace.y[i] for trace in stacked) for i in range(2)] == [20, 20]
+
+
+def test_station_day_chart_draws_returns_below_the_line_but_reads_them_true():
+    fig = ui.station_day_figure(*_station_day())
+    bars = {trace.name: trace for trace in fig.data if trace.type == "bar"}
+    assert list(bars["Rentals"].y) == [3]
+    assert list(bars["Returns"].y) == [-2]
+    assert list(bars["Returns"].customdata) == [2]       # what the hover shows
+
+
+def test_station_day_chart_takes_its_colours_from_the_picked_theme():
+    themes.save_choice(config.THEME_FILE, "papier")
+    papier = themes.THEMES["papier"]
+    fig = ui.station_day_figure(*_station_day())
+    colours = {trace.name: trace.line.color for trace in fig.data
+               if trace.type == "scatter"}
+    assert colours["Mechanical bikes"] == papier.ok
+    assert colours["Electric bikes"] == papier.note
+    assert colours["Unaccounted"] == papier.caution
+
+
+def test_station_day_header_escapes_what_it_is_given():
+    html = ui.station_day_header_html(
+        "A <b> & B", "Flagged · suspicion 81%", "#F0685C", "20 docks",
+        [("Free docks", 5), ("Rentals seen", 12)])
+    assert "A &lt;b&gt; &amp; B" in html
+    assert "<b>5</b><span>Free docks</span>" in html
+    assert "<b>12</b><span>Rentals seen</span>" in html
+    assert 'style="color:#F0685C"' in html
```

- [ ] **Step 2: Run them to verify they fail**

Run: `python -m pytest tests/test_ui.py -q -k station_day`
Expected: 4 failures — `AttributeError: module 'velib.ui' has no attribute 'station_day_figure'` (and `'station_day_header_html'`).

- [ ] **Step 3: Add the helpers to `velib/ui.py`**

```diff
--- a/velib/ui.py	2026-10-01 14:45:39.276755013 +0200
+++ b/velib/ui.py	2026-10-01 14:51:35.305656996 +0200
@@ -480,6 +480,72 @@
                   live_tooltip_template())
 
 
+# --------------------------------------------------------------------------- #
+# Station day. The panel under the live map for the station that was clicked:
+# who it is, where its docks are now, and where they were through the day.
+# --------------------------------------------------------------------------- #
+
+def _tint(colour, alpha):
+    """A theme colour as a translucent CSS colour, for chart fills."""
+    r, g, b = themes.rgb(colour)
+    return f"rgba({r},{g},{b},{alpha})"
+
+
+def station_day_header_html(name, status, status_colour, window, stats):
+    """The panel's header: the station, its status line, the window the history
+    covers, and a row of (label, value) figures. Every value is escaped."""
+    from html import escape
+    cells = "".join(f"<div><b>{escape(str(value))}</b><span>{escape(label)}</span></div>"
+                    for label, value in stats)
+    return (
+        '<div class="vday">'
+        f'<div class="vday-name">{escape(name)}</div>'
+        f'<div class="vday-status"><span style="color:{status_colour}">'
+        f'{escape(status)}</span> · {escape(window)}</div>'
+        f'<div class="vstats">{cells}</div></div>')
+
+
+def station_day_figure(docks, moves, bucket_minutes=10):
+    """One station's day as two aligned charts (history.dock_history and
+    history.activity). Above, every dock in one of four states, stacked, so the
+    top edge is the capacity. Below, rentals up and returns down per bucket."""
+    import plotly.graph_objects as go
+    from plotly.subplots import make_subplots
+    active = theme()
+    fig = make_subplots(rows=2, cols=1, shared_xaxes=True,
+                        row_heights=[0.72, 0.28], vertical_spacing=0.07)
+    states = (("mechanical", "Mechanical bikes", active.ok, 0.55),
+              ("ebike", "Electric bikes", active.note, 0.55),
+              ("unaccounted", UNACCOUNTED_LABEL.capitalize(), active.caution, 0.65),
+              ("free", "Free docks", active.muted, 0.16))
+    for column, name, colour, alpha in states:
+        fig.add_trace(go.Scatter(
+            x=docks["ts"], y=docks[column], name=name, mode="lines",
+            stackgroup="docks", line=dict(width=0.8, color=colour, shape="hv"),
+            fillcolor=_tint(colour, alpha),
+            hovertemplate="%{y} " + name.lower() + "<extra></extra>"),
+            row=1, col=1)
+    middle = moves["bucket"] + pd.Timedelta(minutes=bucket_minutes) / 2
+    width = bucket_minutes * 60_000 * 0.8          # bar width is in milliseconds
+    fig.add_trace(go.Bar(
+        x=middle, y=moves["rentals"], name="Rentals", width=width,
+        marker_color=active.accent,
+        hovertemplate="%{y} rentals<extra></extra>"), row=2, col=1)
+    fig.add_trace(go.Bar(
+        x=middle, y=-moves["returns"], name="Returns", width=width,
+        marker_color=active.past, customdata=moves["returns"],
+        hovertemplate="%{customdata} returns<extra></extra>"), row=2, col=1)
+    fig.update_layout(height=440, barmode="relative", hovermode="x unified",
+                      legend=dict(orientation="h", x=0, y=1.1, traceorder="normal"),
+                      margin=dict(t=34, r=12, b=34, l=54))
+    grid = dict(gridcolor=active.line, zerolinecolor=active.line,
+                linecolor=active.line)
+    fig.update_xaxes(**grid)
+    fig.update_yaxes(title_text="docks", rangemode="tozero", row=1, col=1, **grid)
+    fig.update_yaxes(title_text=f"per {bucket_minutes} min", row=2, col=1, **grid)
+    return fig
+
+
 def bar_column(label, ceiling, fmt="%.1f%%", color=None, width=None):
     """A table column drawn as a bar from 0 to `ceiling`. The bar is the fault
     colour unless told otherwise: most things worth a bar measure a failure."""
```

- [ ] **Step 4: Add the panel's rules to the shared stylesheet in `velib/themes.py`**

Tokens only — `tests/test_themes.py` fails if a literal colour appears here.

```diff
--- a/velib/themes.py	2026-10-01 14:45:39.276695080 +0200
+++ b/velib/themes.py	2026-10-01 14:47:20.018127594 +0200
@@ -362,6 +362,19 @@
 [data-testid="stMain"] [data-testid="stPageLink-NavLink"]:hover { background:transparent; }
 [data-testid="stMain"] [data-testid="stPageLink-NavLink"]:hover p { color:var(--accent); }
 
+/* Station-day panel under the live map. */
+.vday-name { font-family:var(--display); font-weight:var(--display-weight); font-size:1.6rem;
+  line-height:1.1; letter-spacing:var(--display-tracking); text-transform:var(--display-case);
+  color:var(--text); }
+.vday-status { font-family:var(--mono); font-size:.68rem; letter-spacing:.14em;
+  text-transform:uppercase; color:var(--muted); margin-top:.4rem; }
+.vstats { display:flex; flex-wrap:wrap; gap:.5rem 2.4rem; margin:.9rem 0 .1rem; padding-top:.8rem;
+  border-top:1px solid var(--line); }
+.vstats b { display:block; font-family:var(--mono); font-weight:600; font-size:1.4rem;
+  color:var(--text); font-variant-numeric:tabular-nums; }
+.vstats span { font-family:var(--mono); font-size:.62rem; letter-spacing:.16em;
+  text-transform:uppercase; color:var(--muted); }
+
 /* Rules, links, captions, selection. */
 hr, [data-testid="stDivider"] hr { border-color: var(--line); }
 [data-testid="stMarkdownContainer"] a { color:var(--accent);
```

- [ ] **Step 5: Run the tests**

Run: `python -m pytest tests/test_ui.py tests/test_themes.py -q`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add velib/ui.py velib/themes.py tests/test_ui.py
git commit -m "feat(ui): station-day chart and header, in the active theme"
```

---

### Task 3: Click a station; scrub on the page

**Files:**
- Modify: `views/7_Live_map.py`

No unit test: this is Streamlit wiring around functions tested in Tasks 1 and 2. Step 3 is the check.

- [ ] **Step 1: Edit `views/7_Live_map.py`**

Four things change: the "Follow live" checkbox leaves the sidebar; `selected_station()` and `render_station_day()` are added above `render_live()`; the time control is drawn at the top of `render_live()`; and the layer gets an `id`, the chart a `key` and `on_select="rerun"`, with the panel rendered after the caption. (`on_select` requires every layer to have an `id`, or the selection does not survive a rerun.)

```diff
--- a/views/7_Live_map.py	2026-10-01 14:45:39.276250180 +0200
+++ b/views/7_Live_map.py	2026-10-01 14:47:20.018330547 +0200
@@ -20,7 +20,7 @@
 
 sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
 
-from velib import config, detect, rentals, ui  # noqa: E402
+from velib import config, detect, history, rentals, ui  # noqa: E402
 
 REFRESH_SECONDS = 60   # the Velib GBFS feed refreshes about once a minute
 CITY = "paris"         # the focus box is in Paris; Lyon has no stations here
@@ -56,8 +56,6 @@
     help="A dock gap must survive this many consecutive polls (~1 min each) "
          "before a station is flagged, so rebalancing vans and one-off "
          "mis-reports don't trigger it.")
-follow_live = st.sidebar.checkbox("Follow live (latest poll)", value=True,
-                                  key="live_follow", bind="query-params")
 st.sidebar.caption(
     f"Auto-refreshes every {REFRESH_SECONDS}s. The feed itself only updates "
     "about once a minute, so that is as fresh as the data gets.")
@@ -65,6 +63,53 @@
 FOCUS = (config.LIVE_FOCUS.min_lat, config.LIVE_FOCUS.max_lat,
          config.LIVE_FOCUS.min_lon, config.LIVE_FOCUS.max_lon)
 
+MAP_KEY = "live_map"       # Streamlit keeps the map's selection under this key
+LAYER_ID = "stations"
+
+
+def selected_station():
+    """The id of the station last clicked on the map, or None. Clicking it again,
+    or clicking empty map, clears it."""
+    state = st.session_state.get(MAP_KEY)
+    if not state:
+        return None
+    objects = state["selection"]["objects"].get(LAYER_ID, [])
+    return objects[0]["station_id"] if objects else None
+
+
+def render_station_day(station, snaps, events, as_of):
+    """The panel for the clicked station: where its docks were through the day."""
+    docks = history.dock_history(snaps, station["station_id"], as_of)
+    moves = history.activity(events, station["station_id"], as_of)
+    if docks.empty:
+        st.info(f"No polls for {station['station_name']} on this day yet.")
+        return
+    now = docks.iloc[-1]
+    window = (f"{int(now['capacity'])} docks · {docks['ts'].iloc[0]:%d %b %H:%M}"
+              f"–{docks['ts'].iloc[-1]:%H:%M} UTC · {len(docks)} polls")
+    with st.container(border=True):
+        st.markdown(ui.station_day_header_html(
+            station["station_name"], station["tip_status"], station["tip_color"],
+            window,
+            [("Mechanical", now["mechanical"]), ("Electric", now["ebike"]),
+             ("Free docks", now["free"]),
+             (ui.UNACCOUNTED_LABEL.capitalize(), now["unaccounted"]),
+             ("Rentals seen", moves["rentals"].sum()),
+             ("Returns seen", moves["returns"].sum())]),
+            unsafe_allow_html=True)
+        ui.chart(ui.station_day_figure(docks, moves))
+        uncounted = int(moves["uncounted"].sum())
+        set_aside = (f" {uncounted} poll intervals were set aside as ambiguous "
+                     "(a rebalancing van, a capacity change, or the station not "
+                     "renting) and count no rentals." if uncounted else "")
+        st.caption(
+            "The feed publishes counts per station, not per dock, so this is "
+            "the station's docks as a whole: at each poll every dock is holding "
+            "a mechanical bike, holding an electric one, free, or "
+            f"{ui.UNACCOUNTED_LABEL} ({ui.UNACCOUNTED_NOTE}). Which dock held "
+            "which bike is not published. Rentals and returns are a floor — a "
+            "rental and a return inside the same minute cancel out." + set_aside)
+
 
 @st.fragment(run_every=REFRESH_SECONDS)
 def render_live():
@@ -73,15 +118,27 @@
         st.info("No stations in the focus box yet.")
         return
 
+    # The time control sits on the page, always visible: following the latest
+    # poll by default, and a scrubber over every collected poll once that is
+    # switched off. Options are the display strings themselves, since that is
+    # what the URL binding stores; seconds keep them unique, as two polls can
+    # share a minute.
     times = sorted(snaps["ts"].unique())
+    stamps = {pd.Timestamp(t).strftime("%d %b %H:%M:%S UTC"): t for t in times}
+    follow_col, time_col = st.columns([1, 4], vertical_alignment="bottom")
+    follow_live = follow_col.toggle(
+        "Follow live", value=True, key="live_follow", bind="query-params",
+        help="On: the map shows the latest poll and moves with it. Off: drag "
+             "the slider to replay any poll collected so far.")
     if follow_live or len(times) == 1:
+        time_col.select_slider(
+            "Latest poll — switch off Follow live to scrub back through the day",
+            options=list(stamps), value=list(stamps)[-1], disabled=True)
         as_of = times[-1]
     else:
-        # Options are the display strings themselves, since that is what the URL
-        # binding stores. Seconds keep them unique: two polls can share a minute.
-        stamps = {pd.Timestamp(t).strftime("%d %b %H:%M:%S UTC"): t for t in times}
-        picked = st.select_slider(
-            "Time", options=list(stamps), value=list(stamps)[-1],
+        picked = time_col.select_slider(
+            "Replaying — drag to any poll collected so far",
+            options=list(stamps), value=list(stamps)[-1],
             key="live_time", bind="query-params")
         as_of = stamps[picked]
 
@@ -151,6 +208,9 @@
     cf.loc[out_of_service, ["r", "g", "b", "a"]] = ui.rgba(look.muted, 25)
     cf.loc[out_of_service, ["lr", "lg", "lb", "la"]] = ui.rgba(look.muted, 220)
     cf.loc[out_of_service, "radius"] = 15
+    # The clicked station wears the accent ring, whatever else it is.
+    selected_id = selected_station()
+    cf.loc[cf["station_id"] == selected_id, ["lr", "lg", "lb", "la"]] = ui.rgba(look.accent, 255)
 
     # The day's rentals go into the tooltip as text; the raw columns (one is a
     # timestamp) are dropped again so the map layer is not asked to serialise them.
@@ -160,7 +220,7 @@
 
     deck = pdk.Deck(
         layers=[pdk.Layer(
-            "ScatterplotLayer", data=cf, get_position="[lon, lat]",
+            "ScatterplotLayer", id=LAYER_ID, data=cf, get_position="[lon, lat]",
             get_fill_color="[r, g, b, a]", get_radius="radius",
             stroked=True, get_line_color="[lr, lg, lb, la]",
             line_width_min_pixels=1.5,
@@ -176,7 +236,8 @@
     # column and give the rest of the row to the list a dispatcher reads off.
     map_col, queue_col = st.columns(2, gap="large")
     with map_col:
-        st.pydeck_chart(deck, width="stretch", height=520)
+        st.pydeck_chart(deck, width="stretch", height=520, key=MAP_KEY,
+                        on_select="rerun", selection_mode="single-object")
         ui.heat_legend("0 · healthy", "suspect · 1", "suspicion L")
     with queue_col:
         if flagged_df.empty:
@@ -210,6 +271,12 @@
         f"≥{int(min_persist)} polls, sized by unrentable units). Small = renting "
         f"but below the bar. Hollow grey = {dead_n} out of service.")
 
+    chosen = cf[cf["station_id"] == selected_id]
+    if chosen.empty:
+        st.caption("Click a station on the map to see its docks through the day.")
+    else:
+        render_station_day(chosen.iloc[0], snaps, events, as_of)
+
 
 render_live()
 
```

- [ ] **Step 2: Run the tests**

Run: `python -m pytest -q`
Expected: `1 failed, 256 passed`.

- [ ] **Step 3: Look at it**

Restart Streamlit and open `http://localhost:8501/Live_map`:

- Above the metrics: a **Follow live** toggle and a greyed slider at the latest poll. Switch the toggle off: the slider becomes draggable and its label changes; drag it back and the metrics, map and "As of" all move. The URL gains `live_follow` and `live_time`.
- Under the map: "Click a station on the map to see its docks through the day."
- Click a station: it gets an accent ring, and a bordered panel appears above "How this is calculated" with the station's name, status line, six figures and the two-row chart. The stacked chart's top edge is flat at the capacity.
- Wait a minute for the auto-refresh: the panel is still there.
- Click the station again: the panel closes.
- Switch theme: the chart and header follow it.

- [ ] **Step 4: Commit**

```bash
git add views/7_Live_map.py
git commit -m "feat(ui): click a station for its day; time scrubber on the page"
```

---

### Task 4: Document it

**Files:**
- Modify: `README.md`

- [ ] **Step 1:** In the "Live map" section, insert before the paragraph beginning "The sidebar controls and the scrubber position are kept in the URL":

```markdown
Above the map, **Follow live** keeps the page on the latest poll; switch it off
and the slider beside it replays any poll collected so far, with everything on
the page (flags, tooltips, the panel below) recomputed as of that moment.

Clicking a station opens a panel under the map with its day so far: every dock
stacked by state — holding a mechanical bike, holding an electric one, free, or
unaccounted for — so the top edge is the capacity, and beneath it the rentals
and returns seen per ten minutes. The clicked station wears an accent ring;
click it again, or click empty map, to close the panel. The feed publishes
counts per station, never per dock, so this is the station's docks as a whole:
which dock held which bike is not something it can show.
```

- [ ] **Step 2: Commit**

```bash
git add README.md
git commit -m "docs: the station-day panel and the on-page time control"
```

---

### Task 5: One row per dock — the slot strip (amendment)

**Files:**
- Modify: `velib/history.py` (`slot_history()`, `sat_all_day()`)
- Modify: `velib/ui.py` (`station_day_figure()` takes the slot grid and draws a heatmap)
- Modify: `views/7_Live_map.py`
- Test: `tests/test_history.py`, `tests/test_ui.py`

**The constraint, and the choice that follows from it.** The feed has no dock ids, so rows cannot be physical docks. They are slots: `slot_history` lays each poll's counts onto a fixed set of rows so that as little as possible changes from one poll to the next. Two rules decide which row changes:

- when a bike has to leave, it is the **most recent arrival** in that state (last in, first out), topmost first;
- when a dock is filled, it is the one **most recently emptied**, lowest first — so a return goes back into the gap a rental left.

Last-in-first-out is the conservative choice for a tool that hunts for bikes nobody rents: a row that holds the same kind of bike at every poll is the *most* that could have sat untouched all day. `sat_all_day()` counts those rows and the panel labels the figure "Sat all day, at most". First-in-first-out would have drawn the same counts with no long rows at all, hiding exactly what the mechanic is looking for.

A break in collection longer than five minutes gets a blank column, so the strip shows a hole instead of stretching the last poll across it. If the station's capacity changes, or the feed reports more bikes and free docks than capacity, there are as many rows as the largest total seen, and rows the station does not have at a poll are blank.

- [ ] **Step 1: Write the failing tests** (append to `tests/test_history.py`; replace the three stacked-chart tests in `tests/test_ui.py`)

```diff
--- a/tests/test_history.py	2026-10-01 18:34:22.428373900 +0200
+++ b/tests/test_history.py	2026-10-01 18:34:22.433150834 +0200
@@ -106,3 +106,80 @@
     assert moves["rentals"].sum() == 1
     assert history.activity(events, "1", T0 + timedelta(days=1)).empty
     assert history.activity(rentals.infer_events(frame([])), "1", T0).empty
+
+
+M, E, U, F, N = (history.SLOT_MECHANICAL, history.SLOT_EBIKE,
+                 history.SLOT_UNACCOUNTED, history.SLOT_FREE, history.SLOT_NONE)
+
+
+def slots_of(rows, as_of_min=600, **kwargs):
+    docks = history.dock_history(frame(rows), "1", T0 + timedelta(minutes=as_of_min))
+    return history.slot_history(docks, **kwargs)
+
+
+def test_slots_start_filled_from_the_bottom_bikes_first():
+    slots = slots_of([snap(0, 2, 1, 2, capacity=6)])       # 2 mech, 1 elec, 1 unacc, 2 free
+    assert slots.index.tolist() == [1, 2, 3, 4, 5, 6]
+    assert slots.iloc[:, 0].tolist() == [M, M, E, U, F, F]
+
+
+def test_every_column_holds_exactly_the_counts_the_feed_reported():
+    rows = [snap(0, 9, 4, 5), snap(1, 8, 4, 6), snap(2, 8, 5, 5), snap(3, 6, 5, 9),
+            snap(4, 7, 3, 8)]
+    docks = history.dock_history(frame(rows), "1", T0 + timedelta(minutes=9))
+    slots = history.slot_history(docks)
+    for column, (_, poll) in zip(slots.columns, docks.iterrows()):
+        counts = slots[column].value_counts()
+        for state, name in ((M, "mechanical"), (E, "ebike"), (F, "free"),
+                            (U, "unaccounted")):
+            assert counts.get(state, 0) == poll[name], (column, name)
+
+
+def test_a_rental_changes_one_slot_and_leaves_the_rest_alone():
+    slots = slots_of([snap(0, 3, 2, 1, capacity=6), snap(1, 2, 2, 2, capacity=6)])
+    before, after = slots.iloc[:, 0], slots.iloc[:, 1]
+    assert (before != after).sum() == 1
+    changed = before[before != after].index[0]
+    assert (before[changed], after[changed]) == (M, F)
+
+
+def test_the_most_recent_arrival_is_the_one_that_leaves():
+    """Last in, first out. So a row that holds a bike all day is the most that
+    could have sat there untouched, never an understatement of the churn."""
+    slots = slots_of([
+        snap(0, 2, 0, 4, capacity=6),      # 2 bikes
+        snap(1, 3, 0, 3, capacity=6),      # one arrives
+        snap(2, 2, 0, 4, capacity=6),      # one leaves: the arrival, not an old one
+    ])
+    assert slots.iloc[:, 0].tolist() == slots.iloc[:, 2].tolist()
+    assert history.sat_all_day(slots) == 2
+
+
+def test_sat_all_day_is_the_fewest_bikes_the_station_ever_held():
+    slots = slots_of([snap(0, 5, 3, 12), snap(1, 2, 1, 17), snap(2, 6, 4, 10)])
+    assert history.sat_all_day(slots) == 3
+
+
+def test_a_break_in_collection_is_drawn_blank_not_as_a_quiet_spell():
+    slots = slots_of([snap(0, 2, 0, 4, capacity=6), snap(1, 2, 0, 4, capacity=6),
+                      snap(90, 1, 0, 5, capacity=6)])
+    assert slots.shape[1] == 4                              # 3 polls + 1 blank
+    blank = slots.iloc[:, 2]
+    assert (blank == N).all()
+    assert blank.name == pd.Timestamp(T0 + timedelta(minutes=2))
+    assert history.sat_all_day(slots) == 1                  # the blank is not a departure
+
+
+def test_a_station_that_grows_or_over_reports_gets_enough_rows():
+    """Capacity 6 then 8, and one poll claiming 9 bikes and free docks in 8."""
+    slots = slots_of([snap(0, 2, 0, 4, capacity=6), snap(1, 2, 0, 6, capacity=8),
+                      snap(2, 3, 0, 6, capacity=8)])
+    assert len(slots) == 9
+    assert (slots.iloc[:, 0] == N).sum() == 3
+    assert (slots.iloc[:, 2] == N).sum() == 0
+
+
+def test_slot_history_of_nothing_is_empty():
+    slots = history.slot_history(history.dock_history(frame([]), "1", T0))
+    assert slots.empty
+    assert history.sat_all_day(slots) == 0
```

```diff
--- a/tests/test_ui.py	2026-10-01 18:34:22.428401572 +0200
+++ b/tests/test_ui.py	2026-10-01 18:35:48.900615018 +0200
@@ -317,25 +317,45 @@
 
 
 def _station_day():
+    """Six docks over three polls: one rental, then one return."""
     from velib import history
     docks = pd.DataFrame({
-        "ts": pd.to_datetime(["2026-10-01T08:00Z", "2026-10-01T08:01Z"]),
-        "mechanical": [9, 8], "ebike": [4, 4], "free": [5, 6],
-        "unaccounted": [2, 2], "capacity": [20, 20], "is_renting": [True, True],
+        "ts": pd.to_datetime(["2026-10-01T08:00Z", "2026-10-01T08:01Z",
+                              "2026-10-01T08:02Z"]),
+        "mechanical": [2, 1, 2], "ebike": [1, 1, 1], "free": [2, 3, 2],
+        "unaccounted": [1, 1, 1], "capacity": [6, 6, 6],
+        "is_renting": [True, True, True],
     }, columns=list(history.DOCK_COLUMNS))
     moves = pd.DataFrame({
         "bucket": pd.to_datetime(["2026-10-01T08:00Z"]),
         "rentals": [3], "returns": [2], "uncounted": [0],
     }, columns=list(history.ACTIVITY_COLUMNS))
-    return docks, moves
+    return history.slot_history(docks), moves
 
 
-def test_station_day_chart_stacks_every_dock_up_to_the_capacity():
-    fig = ui.station_day_figure(*_station_day())
-    stacked = [trace for trace in fig.data if trace.type == "scatter"]
-    assert [trace.name for trace in stacked] == [
-        "Mechanical bikes", "Electric bikes", "Unaccounted", "Free docks"]
-    assert [sum(trace.y[i] for trace in stacked) for i in range(2)] == [20, 20]
+def test_station_day_chart_has_one_row_per_dock_slot_and_one_cell_per_poll():
+    slots, moves = _station_day()
+    strip = ui.station_day_figure(slots, moves).data[0]
+    assert strip.type == "heatmap"
+    assert list(strip.y) == [1, 2, 3, 4, 5, 6]
+    assert strip.z.shape == (6, 3)
+    assert len(strip.x) == 4                    # cell edges: one more than polls
+    assert strip.text[0][0] == "Mechanical bike"
+    assert strip.text[1][1] == "Free"           # slot 2's bike was rented at 08:01
+
+
+def test_station_day_chart_gives_each_state_its_own_band_of_the_colour_scale():
+    """Five states, so state k must own k/5..(k+1)/5 and land in the middle."""
+    themes.save_choice(config.THEME_FILE, "papier")
+    papier = themes.THEMES["papier"]
+    strip = ui.station_day_figure(*_station_day()).data[0]
+    assert (strip.zmin, strip.zmax) == (-0.5, 4.5)
+    bands = {round(edge * 5): colour for edge, colour in strip.colorscale[::2]}
+    r, g, b = themes.rgb(papier.ok)
+    assert bands[1] == f"rgba({r},{g},{b},0.85)"             # mechanical
+    r, g, b = themes.rgb(papier.caution)
+    assert bands[3] == f"rgba({r},{g},{b},0.9)"              # unaccounted
+    assert bands[0] == "rgba(0,0,0,0)"                       # no dock: clear
 
 
 def test_station_day_chart_draws_returns_below_the_line_but_reads_them_true():
@@ -346,17 +366,6 @@
     assert list(bars["Returns"].customdata) == [2]       # what the hover shows
 
 
-def test_station_day_chart_takes_its_colours_from_the_picked_theme():
-    themes.save_choice(config.THEME_FILE, "papier")
-    papier = themes.THEMES["papier"]
-    fig = ui.station_day_figure(*_station_day())
-    colours = {trace.name: trace.line.color for trace in fig.data
-               if trace.type == "scatter"}
-    assert colours["Mechanical bikes"] == papier.ok
-    assert colours["Electric bikes"] == papier.note
-    assert colours["Unaccounted"] == papier.caution
-
-
 def test_station_day_header_escapes_what_it_is_given():
     html = ui.station_day_header_html(
         "A <b> & B", "Flagged · suspicion 81%", "#F0685C", "20 docks",
```

- [ ] **Step 2: Run them to verify they fail**

Run: `python -m pytest tests/test_history.py tests/test_ui.py -q`
Expected: collection error in `test_history.py` — `AttributeError: module 'velib.history' has no attribute 'SLOT_MECHANICAL'`.

- [ ] **Step 3: Add the slot history to `velib/history.py`**

```diff
--- a/velib/history.py	2026-10-01 18:34:22.427661746 +0200
+++ b/velib/history.py	2026-10-01 18:35:01.861624358 +0200
@@ -78,3 +78,93 @@
     ).groupby("bucket")
     out = grouped[["rentals", "returns", "uncounted"]].sum().astype(int)
     return out.reset_index()[list(ACTIVITY_COLUMNS)]
+
+
+# --------------------------------------------------------------------------- #
+# Dock slots. The same day, drawn one row per dock.
+#
+# The feed gives counts, so the rows are slots, not the station's numbered
+# docks: nothing says which physical dock a bike is in. The counts are laid onto
+# the rows so that as little as possible changes from one poll to the next, and
+# when a bike has to leave it is the most recent arrival that goes (last in,
+# first out). That choice is the conservative one for this tool: a row that
+# holds a bike from the first poll to the last is the MOST that could have sat
+# there untouched all day. The truth may be fewer; it cannot be more.
+# --------------------------------------------------------------------------- #
+
+SLOT_NONE, SLOT_MECHANICAL, SLOT_EBIKE, SLOT_UNACCOUNTED, SLOT_FREE = range(5)
+
+# Bottom-up fill order, with the dock_history column each state is counted in.
+SLOT_STATES = ((SLOT_MECHANICAL, "mechanical"), (SLOT_EBIKE, "ebike"),
+               (SLOT_UNACCOUNTED, "unaccounted"), (SLOT_FREE, "free"))
+_OCCUPIED = (SLOT_MECHANICAL, SLOT_EBIKE, SLOT_UNACCOUNTED)
+
+
+def slot_history(docks, gap_minutes=5):
+    """
+    dock_history as a grid: one row per dock slot (1 at the bottom), one column
+    per poll, each cell a SLOT_* state. Every column holds exactly the counts
+    the feed reported at that poll.
+
+    There are as many rows as the most docks the station ever reported that day
+    (its capacity, or more where the feed over-counts); rows it does not have
+    at a given poll are SLOT_NONE. A break in collection longer than gap_minutes
+    is given a column of SLOT_NONE just after the last poll before it, so the
+    chart shows a hole instead of stretching that poll across the break.
+    """
+    if docks.empty:
+        return pd.DataFrame()
+    names = [name for _, name in SLOT_STATES]
+    counts = docks[names].astype(int)
+    rows = int(max(counts.sum(axis=1).max(), docks["capacity"].fillna(0).max()))
+    gap = pd.Timedelta(minutes=gap_minutes)
+
+    state = [SLOT_NONE] * rows
+    since = [0] * rows                  # the poll at which each slot took its state
+    columns, previous = {}, None
+    for poll, (ts, row) in enumerate(zip(docks["ts"], counts.itertuples(index=False))):
+        if previous is not None and ts - previous > gap:
+            columns[previous + pd.Timedelta(minutes=1)] = [SLOT_NONE] * rows
+        target = {code: int(getattr(row, name)) for code, name in SLOT_STATES}
+        target[SLOT_NONE] = rows - sum(target.values())
+
+        # Release what each state has too many of. An occupied slot gives up its
+        # most recent arrival, topmost first; an empty one is refilled where it
+        # was most recently emptied, lowest first, so a return goes back into
+        # the gap a rental left.
+        released = []
+        for code in target:
+            held = [slot for slot in range(rows) if state[slot] == code]
+            surplus = len(held) - target[code]
+            if surplus > 0:
+                topmost = code in _OCCUPIED
+                held.sort(key=lambda slot: (-since[slot], -slot if topmost else slot))
+                released += held[:surplus]
+        for slot in released:
+            state[slot] = None
+        released.sort()
+        for code in (*[code for code, _ in SLOT_STATES], SLOT_NONE):
+            short = target[code] - state.count(code)
+            for slot in released[:short]:
+                state[slot], since[slot] = code, poll
+            released = released[short:]
+
+        columns[ts] = list(state)
+        previous = ts
+    return pd.DataFrame(columns, index=pd.RangeIndex(1, rows + 1, name="slot"))
+
+
+def sat_all_day(slots):
+    """
+    How many slots held the same kind of bike at every poll: the most bikes that
+    could have sat at the station untouched all day (see the note above — an
+    upper bound, not a count of broken bikes). Breaks in collection are skipped.
+    """
+    if slots.empty:
+        return 0
+    polled = slots.loc[:, (slots != SLOT_NONE).any(axis=0)]
+    if polled.empty:
+        return 0
+    first = polled.iloc[:, 0]
+    unchanged = polled.eq(first, axis=0).all(axis=1)
+    return int((unchanged & first.isin([SLOT_MECHANICAL, SLOT_EBIKE])).sum())
```

- [ ] **Step 4: Draw it — replace `station_day_figure()` in `velib/ui.py`**

`ui.py` now imports `history` (a pure module, so no cycle). The heatmap's x values are cell *edges* (one more than there are polls) so that each cell runs from its own poll to the next. Five states share one stepped colour scale: with `zmin=-0.5, zmax=4.5`, state *k* lands in the middle of the band *k*/5…(*k*+1)/5. A heatmap has no legend entries, so four empty scatter traces supply the swatches.

```diff
--- a/velib/ui.py	2026-10-01 18:34:22.427718433 +0200
+++ b/velib/ui.py	2026-10-01 18:35:48.900351691 +0200
@@ -6,7 +6,7 @@
 import pandas as pd
 import streamlit as st
 
-from velib import config, themes
+from velib import config, history, themes
 
 SOURCE_LABELS = {
     "archive2021": "2020-21 archive (lovasoa)",
@@ -505,26 +505,45 @@
         f'<div class="vstats">{cells}</div></div>')
 
 
-def station_day_figure(docks, moves, bucket_minutes=10):
-    """One station's day as two aligned charts (history.dock_history and
-    history.activity). Above, every dock in one of four states, stacked, so the
-    top edge is the capacity. Below, rentals up and returns down per bucket."""
+def station_day_figure(slots, moves, bucket_minutes=10):
+    """One station's day as two aligned charts (history.slot_history and
+    history.activity). Above, one row per dock slot, coloured by what the slot
+    held at each poll. Below, rentals up and returns down per bucket."""
     import plotly.graph_objects as go
     from plotly.subplots import make_subplots
     active = theme()
+    clear = "rgba(0,0,0,0)"
+    states = ((history.SLOT_NONE, "no dock", clear),
+              (history.SLOT_MECHANICAL, "Mechanical bike", _tint(active.ok, 0.85)),
+              (history.SLOT_EBIKE, "Electric bike", _tint(active.note, 0.85)),
+              (history.SLOT_UNACCOUNTED, UNACCOUNTED_LABEL.capitalize(),
+               _tint(active.caution, 0.9)),
+              (history.SLOT_FREE, "Free", _tint(active.muted, 0.14)))
+    names = {code: name for code, name, _ in states}
+    # A stepped colour scale: state k owns the band k/5 .. (k+1)/5, and with the
+    # z range set half a step wide of the codes each code lands mid-band.
+    scale = [[edge / len(states), colour] for code, _, colour in states
+             for edge in (code, code + 1)]
+
+    strip = min(max(9 * len(slots), 150), 640)
+    bars = 110
     fig = make_subplots(rows=2, cols=1, shared_xaxes=True,
-                        row_heights=[0.72, 0.28], vertical_spacing=0.07)
-    states = (("mechanical", "Mechanical bikes", active.ok, 0.55),
-              ("ebike", "Electric bikes", active.note, 0.55),
-              ("unaccounted", UNACCOUNTED_LABEL.capitalize(), active.caution, 0.65),
-              ("free", "Free docks", active.muted, 0.16))
-    for column, name, colour, alpha in states:
+                        row_heights=[strip, bars], vertical_spacing=0.06)
+    # Each cell runs from its own poll to the next, so the x values are edges:
+    # one more than there are columns.
+    edges = [*slots.columns, slots.columns[-1] + pd.Timedelta(minutes=1)]
+    fig.add_trace(go.Heatmap(
+        x=edges, y=list(slots.index), z=slots.to_numpy(),
+        text=slots.map(names.get).to_numpy(),
+        zmin=-0.5, zmax=len(states) - 0.5, colorscale=scale, showscale=False,
+        ygap=1, hoverongaps=False,
+        hovertemplate="%{x|%H:%M} · slot %{y} · %{text}<extra></extra>"),
+        row=1, col=1)
+    for code, name, colour in states[1:]:          # legend swatches only
         fig.add_trace(go.Scatter(
-            x=docks["ts"], y=docks[column], name=name, mode="lines",
-            stackgroup="docks", line=dict(width=0.8, color=colour, shape="hv"),
-            fillcolor=_tint(colour, alpha),
-            hovertemplate="%{y} " + name.lower() + "<extra></extra>"),
-            row=1, col=1)
+            x=[None], y=[None], mode="markers", name=name,
+            marker=dict(symbol="square", size=11, color=colour,
+                        line=dict(width=1, color=active.line))), row=1, col=1)
     middle = moves["bucket"] + pd.Timedelta(minutes=bucket_minutes) / 2
     width = bucket_minutes * 60_000 * 0.8          # bar width is in milliseconds
     fig.add_trace(go.Bar(
@@ -535,13 +554,16 @@
         x=middle, y=-moves["returns"], name="Returns", width=width,
         marker_color=active.past, customdata=moves["returns"],
         hovertemplate="%{customdata} returns<extra></extra>"), row=2, col=1)
-    fig.update_layout(height=440, barmode="relative", hovermode="x unified",
-                      legend=dict(orientation="h", x=0, y=1.1, traceorder="normal"),
-                      margin=dict(t=34, r=12, b=34, l=54))
+    fig.update_layout(height=strip + bars + 110, barmode="relative",
+                      hovermode="closest",
+                      legend=dict(orientation="h", x=0, y=1.0, yanchor="bottom",
+                                  traceorder="normal"),
+                      margin=dict(t=40, r=12, b=34, l=54))
     grid = dict(gridcolor=active.line, zerolinecolor=active.line,
                 linecolor=active.line)
     fig.update_xaxes(**grid)
-    fig.update_yaxes(title_text="docks", rangemode="tozero", row=1, col=1, **grid)
+    fig.update_yaxes(title_text="dock slot", showgrid=False, row=1, col=1,
+                     linecolor=active.line)
     fig.update_yaxes(title_text=f"per {bucket_minutes} min", row=2, col=1, **grid)
     return fig
 
```

- [ ] **Step 5: Feed it from the view**

```diff
--- a/views/7_Live_map.py	2026-10-01 18:34:22.427208411 +0200
+++ b/views/7_Live_map.py	2026-10-01 18:35:48.900512866 +0200
@@ -84,6 +84,7 @@
     if docks.empty:
         st.info(f"No polls for {station['station_name']} on this day yet.")
         return
+    slots = history.slot_history(docks)
     now = docks.iloc[-1]
     window = (f"{int(now['capacity'])} docks · {docks['ts'].iloc[0]:%d %b %H:%M}"
               f"–{docks['ts'].iloc[-1]:%H:%M} UTC · {len(docks)} polls")
@@ -95,20 +96,26 @@
              ("Free docks", now["free"]),
              (ui.UNACCOUNTED_LABEL.capitalize(), now["unaccounted"]),
              ("Rentals seen", moves["rentals"].sum()),
-             ("Returns seen", moves["returns"].sum())]),
+             ("Returns seen", moves["returns"].sum()),
+             ("Sat all day, at most", history.sat_all_day(slots))]),
             unsafe_allow_html=True)
-        ui.chart(ui.station_day_figure(docks, moves))
+        ui.chart(ui.station_day_figure(slots, moves))
         uncounted = int(moves["uncounted"].sum())
         set_aside = (f" {uncounted} poll intervals were set aside as ambiguous "
                      "(a rebalancing van, a capacity change, or the station not "
                      "renting) and count no rentals." if uncounted else "")
         st.caption(
-            "The feed publishes counts per station, not per dock, so this is "
-            "the station's docks as a whole: at each poll every dock is holding "
-            "a mechanical bike, holding an electric one, free, or "
-            f"{ui.UNACCOUNTED_LABEL} ({ui.UNACCOUNTED_NOTE}). Which dock held "
-            "which bike is not published. Rentals and returns are a floor — a "
-            "rental and a return inside the same minute cancel out." + set_aside)
+            "One row per dock, but the rows are **slots, not the station's "
+            "numbered docks**: the feed publishes counts per station — so many "
+            "mechanical bikes, electric bikes, free docks, and the rest "
+            f"{ui.UNACCOUNTED_LABEL} ({ui.UNACCOUNTED_NOTE}) — and never says "
+            "which dock is which. The counts are laid onto the rows so that as "
+            "little as possible changes between polls, and when a bike leaves it "
+            "is taken to be the most recent arrival. A row that holds a bike all "
+            "day is therefore the *most* that could have sat there untouched, "
+            "not proof that one did. A blank column is a break in collection. "
+            "Rentals and returns are a floor — a rental and a return inside the "
+            "same minute cancel out." + set_aside)
 
 
 @st.fragment(run_every=REFRESH_SECONDS)
```

- [ ] **Step 6: Run the tests**

Run: `python -m pytest -q`
Expected: `1 failed, 264 passed`.

- [ ] **Step 7: Look at it**

Restart Streamlit, open the Live map and click a busy, in-service station. The panel shows one thin row per dock with time left to right: long unbroken bars for bikes that never left, short ones for bikes that came and went, an amber row where a dock is unaccounted for, faint rows for free docks. Hovering a cell reads e.g. `11:05 · slot 7 · Electric bike`. The seventh figure in the header reads "Sat all day, at most". The caption says the rows are slots, not numbered docks.

- [ ] **Step 8: Commit**

```bash
git add velib/history.py velib/ui.py views/7_Live_map.py tests/test_history.py tests/test_ui.py README.md
git commit -m "feat(ui): station day as one row per dock slot"
```

---

## Out of scope

- True per-dock history. The open feed does not publish dock or bike ids. Vélib's own app may use a private API that does; it was offered to the user and not chosen, and was not verified.
- Picking a station from the dispatch-queue table. The map click is the one way in.
- Keeping the open panel in the URL. The map's selection lives in the session, so a browser refresh closes it.
