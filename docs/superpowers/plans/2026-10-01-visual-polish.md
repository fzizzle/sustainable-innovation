# Visual Polish Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Finish the "Nocturne field-monitor" look so every page, chart, table and map speaks one visual language, and fix the places where the current theme is quietly broken.

**Architecture:** All colour and type stays in `velib/ui.py` (plus `.streamlit/config.toml` for the canvas-drawn tables that CSS cannot reach). Pages stop hard-coding colours and call small helpers instead: one heat ramp for maps, chart scales and legends; fixed colours per dataset and per metric; bar columns for tables. Navigation moves from Streamlit's automatic `pages/` listing to an explicit, grouped `st.navigation` router in `app.py`.

**Tech Stack:** Python 3.14, Streamlit 1.64, Plotly 7.1, pydeck 0.9, pandas 3.0, pytest 9.

**Status (2026-10-01):** Done. Tasks 1–9 are implemented and committed, one commit per task (`1 failed, 190 passed`, the failure being the known raw-data test). Do not re-apply the edits; the "Find" blocks describe the tree at `9d74a96`.

---

## Design direction

Keep the existing identity — a dark ink-green control room, Fraunces headlines, IBM Plex Mono numerals — and make it consistent. The one rule the theme already states is the one this plan enforces everywhere:

| Colour | Hex | Means |
|---|---|---|
| mint | `#40E0A0` | healthy, available, live |
| amber | `#E7B53F` | caution; the **empty** rate |
| sky | `#6FB4FF` | a note; the **full** rate |
| red | `#F2614F` | fault, suspect; **either** rate, scores |
| sage | `#93A09A` | muted, the past |

What is wrong today (all observed in the running app, Streamlit 1.64):

1. **Three different green→red ramps.** `4_Map.py`, `6_Broken_bikes.py` and `7_Live_map.py` each compute raw `rgb(255·s, 200·(1−s), 60)` by hand, with different constants, and the Live map's legend is a fourth hand-written gradient. None use the theme's mint/amber/red, and the midpoint is a muddy brown.
2. **Charts ignore the theme.** `st.plotly_chart` defaults to `theme="streamlit"`, which repaints fonts and colours over the `velib` Plotly template. Charts also use `"Reds"` (near-white at the low end, glaring on dark) and two hard-coded hexes; the same dataset is a different colour on different charts, and "Live log" is drawn in fault-red.
3. **Alerts are mis-coloured.** The CSS styles the outer `stAlert`, but Streamlit paints the severity fill on the inner `stAlertContainer`: errors render as a red slab with a mint (= healthy) edge.
4. **The standfirst is in the wrong font.** `.vmast-standfirst` loses a specificity fight and renders in sans, not Fraunces italic.
5. **The sidebar reads "app".** The landing page is listed under its filename, pages are an ungrouped flat list, and the wordmark sits *below* the navigation.
6. **Tables are raw numbers** in Streamlit's default font (they are drawn on a canvas, so the CSS font never reaches them).
7. **Live map:** context stations are drawn at 22% alpha and are effectively invisible; the map sits between two empty columns; "As of" truncates to `01 Oct 1…`; metric deltas carry a meaningless ↑ arrow; `use_container_width` logs a deprecation warning on every refresh.
8. **The landing page is a dead end.** With no aggregates built it shows one error and stops, though both detector pages work without them; and its "Where to look" list is plain text, not links.

## Before you start

- **Working tree.** Written against commit `9d74a96` (the detached collector and its sidebar switch). Every "Find" block below was checked against that commit. If one does not match, the file has moved on: stop and re-read it — do not guess.
- **All commands run from `velib-explorer/`** with the venv active (`. .venv/bin/activate`).
- **Baseline tests:** `python -m pytest -q` → `1 failed, 182 passed`. The one failure, `tests/test_config.py::test_raw_inputs_that_must_already_exist`, is pre-existing: it needs the raw files under `velib-data/`, which are not in the repo. It should be the only failure throughout.
- **Restart Streamlit after editing `velib/ui.py`.** A running server keeps the old module and pages fail with `AttributeError: module 'velib.ui' has no attribute …`. Stop it by PID, not `pkill -f` (which also matches your own shell):

  ```bash
  kill "$(ss -ltnp | grep ':8501' | grep -o 'pid=[0-9]*' | cut -d= -f2)"
  streamlit run app.py --server.headless true --server.port 8501
  ```

- **Seeing pages 1–5.** They need built aggregates (`python3 -m velib.build`, which needs the raw data). Without them those pages stop at "No aggregates built yet"; the Broken bikes and Live map pages only need poller snapshots.

## File structure

| File | Change | Responsibility |
|---|---|---|
| `velib/ui.py` | modify | Palette constants, heat ramp, table bar columns, `chart()`, `index_card()`, theme CSS, Plotly template |
| `.streamlit/config.toml` | modify | Fonts and borders for canvas-drawn widgets |
| `app.py` | rewrite | Router only: declares pages and their grouping |
| `pages/` → `views/` | rename | Page scripts (see Task 4 for why the name matters) |
| `views/0_Home.py` | create | The landing page (content moved out of `app.py`) |
| `views/1…7_*.py` | modify | Use the helpers; no hard-coded colours |
| `tests/test_ui.py` | modify | Tests for the pure helpers |
| `tests/test_app.py` | create | Router + landing page smoke test |
| `README.md` | modify | Document the conventions |

---

### Task 1: One palette, one heat ramp

**Files:**
- Modify: `velib/ui.py`
- Test: `tests/test_ui.py`

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_ui.py` (`pd` and `ui` are already imported in that file):

```python
def test_heat_ramp_runs_mint_to_amber_to_red():
    colours = ui.heat_columns(pd.Series([0.0, 0.5, 1.0]))
    assert colours.loc[0].tolist() == [43, 158, 115]     # MINT_DIM
    assert colours.loc[1].tolist() == [231, 181, 63]     # AMBER
    assert colours.loc[2].tolist() == [242, 97, 79]      # RED


def test_heat_ramp_clamps_and_draws_a_missing_score_as_healthy():
    """A NaN share used to crash the map layer's int cast."""
    colours = ui.heat_columns(
        pd.Series([-1.0, 2.0, float("nan")], index=["low", "high", "none"]))
    assert colours.loc["low"].tolist() == [43, 158, 115]
    assert colours.loc["high"].tolist() == [242, 97, 79]
    assert colours.loc["none"].tolist() == [43, 158, 115]


def test_heat_columns_assign_straight_onto_a_frame():
    frame = pd.DataFrame({"share": [0.0, 1.0]}, index=[7, 9])
    frame[["r", "g", "b"]] = ui.heat_columns(frame["share"])
    assert frame.loc[9, ["r", "g", "b"]].tolist() == [242, 97, 79]


def test_charts_and_legend_use_the_same_ramp_as_the_maps():
    assert [colour for _, colour in ui.HEAT_SCALE] == list(ui.HEAT_STOPS)
    html = ui.heat_legend_html("0%", "17.5% or worse", "empty rate")
    for stop in ui.HEAT_STOPS:
        assert stop in html
    for label in ("0%", "17.5% or worse", "empty rate"):
        assert label in html


def test_every_dataset_has_a_colour_keyed_by_its_chart_label():
    assert set(ui.source_color_map()) == set(ui.SOURCE_LABELS.values())
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_ui.py -q`
Expected: 5 failures, each `AttributeError: module 'velib.ui' has no attribute 'heat_columns'` (or `'HEAT_SCALE'`, `'source_color_map'`).

- [ ] **Step 3: Implement**

Two edits to `velib/ui.py`.

**Edit 1.** Add the numpy import at the top of the file.

Find:

```python
import pandas as pd
import streamlit as st
```

Replace with:

```python
import numpy as np
import pandas as pd
import streamlit as st
```

**Edit 2.** Update the theme banner comment and add the palette and heat-ramp helpers directly above `_THEME_CSS`.

Find:

```python
# fault/suspect (the hot end of the broken-bike map). apply_theme() injects the
# CSS, a sidebar wordmark, and a matching Plotly template; masthead() renders the
# one consistent page header.
# --------------------------------------------------------------------------- #

_THEME_CSS = """
```

Replace with:

```python
# fault/suspect (the hot end of the broken-bike map). apply_theme() injects the
# CSS and a matching Plotly template; masthead() renders the one consistent page
# header. Every colour a page needs is named here, so no page hard-codes a hex.
# --------------------------------------------------------------------------- #

MINT, MINT_DIM = "#40E0A0", "#2B9E73"
AMBER, RED = "#E7B53F", "#F2614F"
SKY, SAGE = "#6FB4FF", "#93A09A"

# Datasets fade with age: the lockdown archive is sage, Dec 2025 sky, live mint.
SOURCE_COLORS = {"archive2021": SAGE, "kaggle2025": SKY, "live": MINT}

# Both failure modes are faults, so neither gets mint. Empty = amber (no bike),
# full = sky (no dock), either = red.
METRIC_COLORS = {"empty_pct": AMBER, "full_pct": SKY, "bad_pct": RED}

# The one heat ramp: healthy mint -> caution amber -> fault red. Maps, Plotly
# continuous scales and the legend bar all read from these three stops.
HEAT_STOPS = (MINT_DIM, AMBER, RED)
HEAT_SCALE = [[0.0, HEAT_STOPS[0]], [0.5, HEAT_STOPS[1]], [1.0, HEAT_STOPS[2]]]


def source_color_map():
    """Plotly color_discrete_map keyed by the dataset labels the charts show."""
    return {SOURCE_LABELS[s]: colour for s, colour in SOURCE_COLORS.items()}


def _hex_rgb(colour):
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


def heat_columns(share):
    """r/g/b integer columns for a 0..1 share, on the mint -> amber -> red ramp.

    Out-of-range shares clamp and missing ones read as 0, so a station with no
    score is drawn healthy rather than crashing the map layer.
    """
    clean = pd.to_numeric(share, errors="coerce").fillna(0.0).clip(0.0, 1.0)
    stops = [_hex_rgb(colour) for colour in HEAT_STOPS]
    return pd.DataFrame(
        {channel: np.interp(clean, [0.0, 0.5, 1.0], [stop[i] for stop in stops])
         .round().astype(int)
         for i, channel in enumerate("rgb")},
        index=clean.index)


def heat_legend_html(low, high, title=""):
    """The legend bar for the heat ramp: a gradient strip over three mono labels."""
    gradient = ", ".join(HEAT_STOPS)
    return (
        '<div class="vlegend">'
        f'<div class="vlegend-bar" style="background:linear-gradient(90deg, {gradient})"></div>'
        f'<div class="vlegend-ends"><span>{low}</span><span>{title}</span>'
        f'<span>{high}</span></div></div>')


def heat_legend(low, high, title=""):
    st.markdown(heat_legend_html(low, high, title), unsafe_allow_html=True)


_THEME_CSS = """
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_ui.py -q`
Expected: `18 passed`

- [ ] **Step 5: Commit**

```bash
git add velib/ui.py tests/test_ui.py
git commit -m "feat(ui): one named palette and heat ramp for maps, charts and legends"
```

---

### Task 2: Table bar columns

**Files:**
- Modify: `velib/ui.py`
- Test: `tests/test_ui.py`

Failure rates sit in single digits. Drawn as bars they are readable at a glance — but only if the bars share a scale across the columns being compared, and that scale is the data's own maximum rather than 100.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_ui.py`:

```python
def test_rate_columns_share_one_scale_and_follow_the_chart_colours():
    frame = pd.DataFrame({"Empty %": [2.0, 6.0], "Full %": [8.5, 1.0]})
    columns = ui.rate_columns(frame)
    assert columns["Empty %"]["type_config"]["max_value"] == 8.5
    assert columns["Full %"]["type_config"]["max_value"] == 8.5
    assert columns["Empty %"]["type_config"]["color"] == ui.AMBER
    assert columns["Full %"]["type_config"]["color"] == ui.SKY


def test_bar_column_keeps_a_usable_scale_for_an_empty_or_all_zero_column():
    assert ui.bar_column("Score", float("nan"))["type_config"]["max_value"] == 1.0
    assert ui.bar_column("Score", 0)["type_config"]["max_value"] == 1.0
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python -m pytest tests/test_ui.py -q`
Expected: 2 failures — `AttributeError: module 'velib.ui' has no attribute 'rate_columns'` and `… 'bar_column'`.

- [ ] **Step 3: Implement**

**Edit 1.** Add the table-column helpers directly above `_THEME_CSS`.

Find:

```python
        f'<span>{high}</span></div></div>')


def heat_legend(low, high, title=""):
    st.markdown(heat_legend_html(low, high, title), unsafe_allow_html=True)


_THEME_CSS = """
```

Replace with:

```python
        f'<span>{high}</span></div></div>')


def heat_legend(low, high, title=""):
    st.markdown(heat_legend_html(low, high, title), unsafe_allow_html=True)


# Table bars follow the same code as the charts; anything else that measures a
# fault (a score, a suspicion, a chronic-failure share) is red.
_RATE_COLORS = {"Empty %": AMBER, "Full %": SKY}


def bar_column(label, ceiling, fmt="%.1f%%", color=RED, width=None):
    """A table column drawn as a bar from 0 to `ceiling`."""
    if not ceiling > 0:
        ceiling = 1.0
    return st.column_config.ProgressColumn(
        label, format=fmt, min_value=0, max_value=float(ceiling), color=color,
        width=width)


def rate_columns(frame, names=("Empty %", "Full %"), fmt="%.2f%%"):
    """Bar columns for failure rates, all on one scale.

    Scaled to the largest value on show rather than 100: failure rates sit in
    the single digits, and against a 0-100 axis every bar is a sliver. Shared
    across the columns so a bar is the same share of the time in each.
    """
    worst = frame[list(names)].max().max()
    return {name: bar_column(name, worst, fmt, _RATE_COLORS.get(name, RED))
            for name in names}


_THEME_CSS = """
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `python -m pytest tests/test_ui.py -q`
Expected: `20 passed`

- [ ] **Step 5: Commit**

```bash
git add velib/ui.py tests/test_ui.py
git commit -m "feat(ui): bar columns for tables, on a shared data-scaled axis"
```

---

### Task 3: Theme — CSS fixes, native-widget fonts, a Plotly template that actually applies

**Files:**
- Modify: `velib/ui.py`
- Modify: `.streamlit/config.toml`

No unit tests: this is CSS and configuration. The existing suite must stay green and Step 4 is a visual check.

- [ ] **Step 1: Edit `velib/ui.py`**

Ten edits, top to bottom of the file.

**Edit 1.** Add `chart()` and `index_card()` directly above `_THEME_CSS`.

Find:

```python
    worst = frame[list(names)].max().max()
    return {name: bar_column(name, worst, fmt, _RATE_COLORS.get(name, RED))
            for name in names}


_THEME_CSS = """
```

Replace with:

```python
    worst = frame[list(names)].max().max()
    return {name: bar_column(name, worst, fmt, _RATE_COLORS.get(name, RED))
            for name in names}


def chart(fig):
    """Render a Plotly figure with our template in charge. Streamlit's own chart
    theme (the default) would repaint the fonts and colours we set."""
    st.plotly_chart(fig, width="stretch", theme=None)


def index_card(number, page, label, blurb):
    """One entry on the landing page's index: a numbered, linked card."""
    with st.container(border=True, height="stretch"):
        st.markdown(f'<div class="vcard-num">{number}</div>', unsafe_allow_html=True)
        st.page_link(page, label=label)
        st.caption(blurb)


_THEME_CSS = """
```

**Edit 2.** Add the sky token to `:root`.

Find:

```python
  --red:    #F2614F;
```

Replace with:

```python
  --red:    #F2614F;
  --sky:    #6FB4FF;
```

**Edit 3.** Metric values: paper-white, not mint. (The old rule set mint on the wrapper, but an earlier rule painted the inner `<p>` paper anyway — this makes it deliberate and sizes it.)

Find:

```python
/* Numbers read as instruments. */
```

Replace with:

```python
/* Numbers read as instruments: paper-white mono on an ink card, mint only on
   the edge, so a row of four stays calm and the colour stays meaningful. */
```

**Edit 4.** Same block, the value rule.

Find:

```python
[data-testid="stMetricValue"] {
  font-family: var(--mono) !important; font-weight:600; color:var(--mint);
  font-variant-numeric: tabular-nums; letter-spacing:-.01em;
}
```

Replace with:

```python
[data-testid="stMetricValue"], [data-testid="stMetricValue"] p {
  font-family: var(--mono) !important; font-weight:600; color:var(--paper);
  font-size:1.9rem; font-variant-numeric: tabular-nums; letter-spacing:-.02em;
}
```

**Edit 5.** Sidebar: move the wordmark into the sidebar header (above the nav) and style the grouped nav. This removes the `.vbrand` rules; leave the `/* Collector status panel. */` block that follows untouched.

Find:

```python
/* Sidebar + wordmark. */
[data-testid="stSidebar"] { background: var(--ink-2); border-right:1px solid var(--line); }
[data-testid="stSidebar"] .block-container { padding-top: 1.2rem; }
.vbrand { font-family:var(--serif); font-weight:600; font-size:1.35rem; color:var(--paper);
  line-height:1; letter-spacing:.01em; padding:.1rem 0 1rem; border-bottom:1px solid var(--line); margin-bottom:1rem; }
.vbrand b { color:var(--mint); }
.vbrand span { display:block; font-family:var(--mono); font-weight:400; font-size:.62rem;
  letter-spacing:.3em; text-transform:uppercase; color:var(--muted); margin-top:.45rem; }
```

Replace with:

```python
/* Sidebar. The wordmark is drawn in the sidebar header, above the page nav. */
[data-testid="stSidebar"] { background: var(--ink-2); border-right:1px solid var(--line); }
[data-testid="stSidebar"] .block-container { padding-top: 1.2rem; }
[data-testid="stSidebarHeader"] { justify-content:flex-start; align-items:baseline; }
[data-testid="stSidebarHeader"]::before, [data-testid="stSidebarHeader"]::after {
  font-family:var(--serif); font-weight:600; font-size:1.45rem; line-height:1; }
[data-testid="stSidebarHeader"]::before { content:"Vélib"; order:0; color:var(--paper); }
[data-testid="stSidebarHeader"]::after { content:"."; order:1; color:var(--mint); }
[data-testid="stLogoSpacer"] { order:2; flex:1; }
[data-testid="stSidebarCollapseButton"] { order:3; }
[data-testid="stNavSectionHeader"], [data-testid="stNavSectionHeader"] * {
  font-family:var(--mono) !important; font-size:.62rem !important; letter-spacing:.26em;
  text-transform:uppercase; color:var(--muted) !important; }
[data-testid="stSidebarNavLink"] { border-radius:8px; transition:background .15s ease; }
[data-testid="stSidebarNavLink"][aria-current="page"] {
  background: rgba(64,224,160,.09); box-shadow: inset 2px 0 0 var(--mint); }
[data-testid="stSidebarNavLink"][aria-current="page"] span { color:var(--paper); }
```

**Edit 6.** Standfirst: the old `.vmast-standfirst` selector lost to `[data-testid="stMarkdownContainer"] p`, so the standfirst rendered in sans. Raise its specificity, then add the legend and index-card rules.

Find:

```python
.vmast-standfirst { font-family:var(--serif); font-style:italic; font-weight:400; color:var(--muted);
  font-size:1.06rem; line-height:1.45; margin:.55rem 0 0; max-width:64ch; }
```

Replace with:

```python
[data-testid="stMarkdownContainer"] p.vmast-standfirst { font-family:var(--serif); font-style:italic;
  font-weight:400; color:var(--muted); font-size:1.1rem; line-height:1.45; margin:.55rem 0 0; max-width:64ch; }

/* Heat-ramp legend, and the landing page's index cards. */
.vlegend { margin:.35rem 0 .9rem; }
.vlegend-bar { height:10px; border-radius:6px; box-shadow:inset 0 0 0 1px var(--line); }
.vlegend-ends { display:flex; justify-content:space-between; font-family:var(--mono);
  font-size:.66rem; letter-spacing:.14em; text-transform:uppercase; color:var(--muted); margin-top:.35rem; }
.vcard-num { font-family:var(--mono); font-size:.66rem; letter-spacing:.24em; color:var(--mint-dim); }
[data-testid="stMain"] [data-testid="stPageLink-NavLink"] { padding-left:0; }
[data-testid="stMain"] [data-testid="stPageLink-NavLink"] p {
  font-family:var(--serif); font-weight:600; font-size:1.2rem; color:var(--paper); }
[data-testid="stMain"] [data-testid="stPageLink-NavLink"]:hover { background:transparent; }
[data-testid="stMain"] [data-testid="stPageLink-NavLink"]:hover p { color:var(--mint); }
```

**Edit 7.** Alerts: the old rule styled the outer `stAlert` wrapper, but Streamlit paints the severity fill on the inner `stAlertContainer`, so errors showed a red slab with a mint edge. Drop the old rule and frame the maps.

Find:

```python
/* Inputs / expanders / alerts / tables — cohesive dark surfaces. */
[data-testid="stExpander"] { border:1px solid var(--line); border-radius:12px; background:var(--ink-2); }
[data-testid="stExpander"] summary { font-family:var(--sans); font-weight:500; }
[data-testid="stExpander"] summary:hover { color:var(--mint); }
[data-testid="stDataFrame"] { border:1px solid var(--line); border-radius:12px; }
[data-testid="stAlert"] { background: var(--ink-2) !important; border:1px solid var(--line);
  border-left:3px solid var(--mint-dim); border-radius:10px; }
```

Replace with:

```python
/* Inputs / expanders / tables / maps — cohesive dark surfaces. */
[data-testid="stExpander"] { border:1px solid var(--line); border-radius:12px; background:var(--ink-2); }
[data-testid="stExpander"] summary { font-family:var(--sans); font-weight:500; }
[data-testid="stExpander"] summary:hover { color:var(--mint); }
[data-testid="stDataFrame"] { border:1px solid var(--line); border-radius:12px; }
[data-testid="stDeckGlJsonChart"] { border:1px solid var(--line); border-radius:12px; overflow:hidden; }
```

**Edit 8.** Add severity-coded alerts above the buttons block.

Find:

```python
/* Buttons. */
```

Replace with:

```python
/* Alerts carry their severity on the edge: sky = note, amber = caution,
   red = fault, mint = good. The fill is a whisper of the same colour. */
[data-testid="stAlertContainer"] { border:1px solid var(--line); border-left:3px solid var(--sky);
  border-radius:10px; background: color-mix(in srgb, var(--sky) 6%, var(--ink-2)) !important; }
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentWarning"]) {
  border-left-color:var(--amber); background: color-mix(in srgb, var(--amber) 7%, var(--ink-2)) !important; }
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentError"]) {
  border-left-color:var(--red); background: color-mix(in srgb, var(--red) 8%, var(--ink-2)) !important; }
[data-testid="stAlertContainer"]:has([data-testid="stAlertContentSuccess"]) {
  border-left-color:var(--mint); background: color-mix(in srgb, var(--mint) 6%, var(--ink-2)) !important; }
[data-testid="stAlertContainer"] p, [data-testid="stAlertContainer"] li { color:var(--paper); }

/* Buttons. */
```

**Edit 9.** Respect reduced-motion preferences at the end of the stylesheet.

Find:

```python
100%{box-shadow:0 0 0 0 rgba(64,224,160,0);} }
</style>
```

Replace with:

```python
100%{box-shadow:0 0 0 0 rgba(64,224,160,0);} }
@media (prefers-reduced-motion: reduce) {
  [data-testid="stMetric"], .vmast, .vmast-live::before { animation:none; }
}
</style>
```

**Edit 10.** Replace everything from the `_SIDEBAR_BRAND = …` line down to (not including) `def masthead(` — that is, `_SIDEBAR_BRAND`, `_plotly_template()` and `apply_theme()`. The wordmark is CSS now, so `apply_theme()` no longer writes to the sidebar.

Find:

```python
_SIDEBAR_BRAND = '<div class="vbrand">Vélib<b>.</b><span>field monitor</span></div>'


def _plotly_template():
    import plotly.graph_objects as go
    return go.layout.Template(layout=dict(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="IBM Plex Sans, sans-serif", color="#C7CEC8", size=13),
        title=dict(font=dict(family="Fraunces, serif", color="#EAEDE8", size=20), x=0.01),
        colorway=["#40E0A0", "#E7B53F", "#F2614F", "#6FB4FF", "#C792EA", "#93A09A"],
        legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(size=12)),
        hoverlabel=dict(font=dict(family="IBM Plex Mono, monospace", size=12),
                        bgcolor="#141C1A", bordercolor="#28332F"),
        xaxis=dict(gridcolor="#1F2A26", zerolinecolor="#28332F", linecolor="#28332F",
                   title=dict(font=dict(size=12, color="#93A09A"))),
        yaxis=dict(gridcolor="#1F2A26", zerolinecolor="#28332F", linecolor="#28332F",
                   title=dict(font=dict(size=12, color="#93A09A"))),
        margin=dict(t=52, r=18, b=46, l=58),
    ))


def apply_theme():
    """Inject the Nocturne theme: CSS, sidebar wordmark, and the Plotly default
    template. Call once at the top of every page, right after set_page_config."""
    import plotly.io as pio
    if "velib" not in pio.templates:
        pio.templates["velib"] = _plotly_template()
    pio.templates.default = "plotly_dark+velib"
    st.markdown(_THEME_CSS, unsafe_allow_html=True)
    st.sidebar.markdown(_SIDEBAR_BRAND, unsafe_allow_html=True)
```

Replace with:

```python
def _plotly_template():
    import plotly.graph_objects as go
    return go.layout.Template(
        data=dict(
            scatter=[go.Scatter(line=dict(width=2.2), marker=dict(size=6))],
            bar=[go.Bar(marker=dict(line=dict(width=0)))]),
        layout=dict(
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font=dict(family="IBM Plex Sans, sans-serif", color="#C7CEC8", size=13),
            title=dict(font=dict(family="Fraunces, serif", color="#EAEDE8", size=20), x=0.01),
            colorway=[SKY, AMBER, MINT, "#C792EA", RED, SAGE],
            colorscale=dict(sequential=HEAT_SCALE),
            barcornerradius=4,
            legend=dict(bgcolor="rgba(0,0,0,0)", font=dict(size=12)),
            hoverlabel=dict(font=dict(family="IBM Plex Mono, monospace", size=12),
                            bgcolor="#141C1A", bordercolor="#28332F"),
            xaxis=dict(gridcolor="#1F2A26", zerolinecolor="#28332F", linecolor="#28332F",
                       title=dict(font=dict(size=12, color="#93A09A"))),
            yaxis=dict(gridcolor="#1F2A26", zerolinecolor="#28332F", linecolor="#28332F",
                       title=dict(font=dict(size=12, color="#93A09A"))),
            margin=dict(t=52, r=18, b=46, l=58),
        ))


def apply_theme():
    """Inject the Nocturne theme: CSS and the Plotly default template. Call once
    at the top of every page, right after set_page_config."""
    import plotly.io as pio
    pio.templates["velib"] = _plotly_template()
    pio.templates.default = "plotly_dark+velib"
    st.markdown(_THEME_CSS, unsafe_allow_html=True)
```

- [ ] **Step 2: Replace `.streamlit/config.toml`**

Tables are drawn on a canvas, so page CSS cannot set their font or borders; these options can. Each font URL deliberately contains no commas — Streamlit splits the value on commas to find fallbacks, so the italic Fraunces (whose URL needs commas) stays in the CSS `@import`.

```toml
# Nocturne field-monitor theme. Fine typography and surfaces are layered on top
# in velib.ui.apply_theme(); these base tokens stop the white first-paint, tint
# the native widgets (sliders, checkboxes, focus rings) in signal mint, and give
# the canvas-drawn tables — which CSS cannot reach — the same fonts and borders.
[theme]
base = "dark"
primaryColor = "#40E0A0"
backgroundColor = "#0E1413"
secondaryBackgroundColor = "#141C1A"
textColor = "#EAEDE8"
linkColor = "#40E0A0"
borderColor = "#28332F"
dataframeHeaderBackgroundColor = "#141C1A"
baseRadius = "0.6rem"
font = "'IBM Plex Sans':https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&display=swap, sans-serif"
headingFont = "Fraunces:https://fonts.googleapis.com/css2?family=Fraunces:wght@600&display=swap, serif"
codeFont = "'IBM Plex Mono':https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500;600&display=swap, monospace"
```

- [ ] **Step 3: Run the tests**

Run: `python -m pytest -q`
Expected: `1 failed, 189 passed` (the known `test_raw_inputs_that_must_already_exist`).

- [ ] **Step 4: Look at it**

Restart Streamlit (see "Before you start") and open `http://localhost:8501/Live_map`. Check:

- The standfirst under the title is Fraunces *italic*, in muted sage — not sans.
- Metric values are paper-white IBM Plex Mono (dotted zero), with a mint left edge on the card.
- The sidebar shows **Vélib.** (mint full stop) at the very top, above the page list. *(The old wordmark block lower down is gone.)*
- The collector panel in the sidebar is unchanged.
- Tables use IBM Plex Sans with ink-green borders.
- Open `http://localhost:8501/Overview` without built aggregates to see an error alert: red left edge and a faint red wash — no mint edge.

- [ ] **Step 5: Commit**

```bash
git add velib/ui.py .streamlit/config.toml
git commit -m "fix(ui): severity-coded alerts, serif standfirst, wordmark above the nav, themed tables"
```

---

### Task 4: Grouped navigation and a landing page that links

**Files:**
- Rename: `pages/` → `views/`
- Rewrite: `app.py`
- Create: `views/0_Home.py`
- Test: `tests/test_app.py`

**Why the rename.** `st.navigation` is supposed to replace the automatic `pages/` listing, but while a directory named `pages/` exists, a cold server that receives a deep link (`/Live_map`) as its first request routes it the old way: the page runs without `app.py`, and the sidebar shows the flat list headed "app". That is exactly the refresh/shared-link case the Live map's `bind="query-params"` exists for. With any other directory name there is no fallback and every request goes through the router. URLs do not change (`/Live_map`, `/Broken_bikes`, …): Streamlit derives them from the file name.

- [ ] **Step 1: Write the failing test**

Create `tests/test_app.py`:

```python
"""Smoke test for the entry point: the router resolves every page file it
declares, and the landing page renders whether or not the datasets are built."""

from streamlit.testing.v1 import AppTest

from velib import config


def test_the_router_runs_and_lands_on_the_index():
    app = AppTest.from_file(str(config.APP_ROOT / "app.py")).run(timeout=60)
    assert not app.exception
    assert any("Vélib′ Data Explorer" in block.value for block in app.markdown)
    assert [header.value for header in app.subheader] == ["The record", "The detector"]
```

- [ ] **Step 2: Run it to verify it fails**

Run: `python -m pytest tests/test_app.py -q`
Expected: FAIL — `AssertionError: assert [] == ['The record', 'The detector']` (today's landing page has no such sections).

- [ ] **Step 3: Rename the directory**

```bash
git mv pages views
```

- [ ] **Step 4: Rewrite `app.py`**

Replace the whole file. It becomes the router and nothing else; each view keeps its own `st.set_page_config` and `ui.apply_theme()` call.

```python
"""Vélib' Data Explorer — entry point. Declares the pages and their grouping."""

import streamlit as st

PAGES = {
    "": [
        st.Page("views/0_Home.py", title="Home", icon=":material/home:", default=True),
    ],
    "The record": [
        st.Page("views/1_Overview.py", title="Overview", icon=":material/inventory_2:"),
        st.Page("views/2_Time_patterns.py", title="Time patterns", icon=":material/schedule:"),
        st.Page("views/3_Stations.py", title="Stations", icon=":material/pedal_bike:"),
        st.Page("views/4_Map.py", title="Map", icon=":material/map:"),
        st.Page("views/5_Era_comparison.py", title="Era comparison", icon=":material/compare_arrows:"),
    ],
    "The detector": [
        st.Page("views/6_Broken_bikes.py", title="Broken bikes", icon=":material/build:"),
        st.Page("views/7_Live_map.py", title="Live map", icon=":material/radar:"),
    ],
}

st.navigation(PAGES).run()
```

- [ ] **Step 5: Create `views/0_Home.py`**

The old landing content, moved here. Two behaviour changes: with no aggregates it shows a caution and carries on (the detector pages work without them) instead of an error and `st.stop()`; and "Where to look" becomes linked cards in two groups that mirror the sidebar.

```python
"""Landing page — what is here, and where to look."""

import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from velib import ui  # noqa: E402

st.set_page_config(page_title="Vélib' Explorer", page_icon="🚲", layout="wide")
ui.apply_theme()
ui.masthead(
    "Vélib′ Data Explorer",
    standfirst="Station availability for the Paris network across three very "
    "different eras — built for the ESILV Sustainable Innovation project on "
    "bike-sharing maintenance, and honest about what each source can and cannot say.")

built = ui.available_sources()
if built:
    cols = st.columns(len(built))
    for col, source in zip(cols, built):
        station = ui.load_agg("station", source)
        timeline = ui.load_agg("timeline", source)
        obs = int(timeline["obs"].sum()) if not timeline.empty else 0
        with col:
            st.metric(ui.SOURCE_LABELS[source], f"{obs:,} obs",
                      f"{len(station):,} stations", delta_color="off",
                      delta_arrow="off")
else:
    st.warning("**The historical datasets are not built yet**, so the pages under "
               "*The record* are empty. From `velib-explorer/`, run "
               "`python3 -m velib.build`. The detector pages read the live poller "
               "and work without it.")

st.subheader("The record")
st.caption("Three archives of station availability, read side by side.")
RECORD = [
    ("views/1_Overview.py", "Overview",
     "What each dataset covers, and what it cannot tell you."),
    ("views/2_Time_patterns.py", "Time patterns",
     "Empty and full rates by hour, weekday and date."),
    ("views/3_Stations.py", "Stations",
     "Which stations fail, and how often."),
    ("views/4_Map.py", "Map",
     "Where they are, and whether height explains it."),
    ("views/5_Era_comparison.py", "Era comparison",
     "2020-21 against Dec 2025 against now."),
]
cells = st.columns(3) + st.columns(3)
for i, (cell, (page, label, blurb)) in enumerate(zip(cells, RECORD), start=1):
    with cell:
        ui.index_card(f"{i:02d}", page, label, blurb)
with cells[5]:
    st.info(
        "**The gap.** Nobody archived Vélib' station status between April 2021 "
        "and December 2025. The upstream collector died when its host moved and "
        "nobody noticed. That hole is real and cannot be filled."
    )

st.subheader("The detector")
st.caption("Our own poller, turned into a list of stations worth a mechanic's trip.")
DETECTOR = [
    ("views/6_Broken_bikes.py", "Broken bikes",
     "The ranked round, a blind field-walk pack, and whether it beats guessing."),
    ("views/7_Live_map.py", "Live map",
     "Les Halles, minute by minute: which stands are flagged right now."),
]
for i, (cell, (page, label, blurb)) in enumerate(zip(st.columns(3), DETECTOR), start=6):
    with cell:
        ui.index_card(f"{i:02d}", page, label, blurb)

ui.show_caveats(built)
```

- [ ] **Step 6: Run the tests**

Run: `python -m pytest -q`
Expected: `1 failed, 190 passed`.

Prove the smoke test guards the router — temporarily break a path and confirm it fails:

```bash
mv views/4_Map.py /tmp/4_Map.py && python -m pytest tests/test_app.py -q; mv /tmp/4_Map.py views/4_Map.py
```

Expected: FAIL with `StreamlitPageNotFoundError: … The file `4_Map.py` could not be found.` Then `python -m pytest tests/test_app.py -q` → `1 passed`.

- [ ] **Step 7: Look at it**

Restart Streamlit, then make the **first** request a deep link: open `http://localhost:8501/Live_map` in a fresh tab. Check:

- Sidebar: **Home**, then a mono `THE RECORD` header over five pages, then `THE DETECTOR` over two. No entry called "app". The current page has a mint left edge.
- Open `http://localhost:8501/`: seven numbered cards (`01`–`07`); each title is a link that navigates; hovering turns it mint. "The gap" note sits in the sixth cell with a sky edge.

- [ ] **Step 8: Commit**

```bash
git add -A app.py views pages tests/test_app.py
git commit -m "feat(ui): grouped navigation and a linked landing page; pages/ -> views/"
```

---

### Task 5: The record pages — charts and tables

**Files:**
- Modify: `views/1_Overview.py`, `views/2_Time_patterns.py`, `views/3_Stations.py`, `views/5_Era_comparison.py`

Every chart goes through `ui.chart(fig)` (so the template applies), datasets and metrics get their fixed colours, and rate columns become bars. No analysis changes.

- [ ] **Step 1: `views/1_Overview.py`**

**Edit 1.** The dataset table: draw the two rates as bars on one shared scale.

Find:

```python
st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
```

Replace with:

```python
overview = pd.DataFrame(rows)
st.dataframe(overview, width="stretch", hide_index=True, column_config=ui.rate_columns(overview))
```

- [ ] **Step 2: `views/2_Time_patterns.py`**

**Edit 1.** Hour-of-day chart: fixed dataset colours, rendered through `ui.chart`.

Find:

```python
    fig = px.line(combined, x="hour", y=metric, color="Dataset", markers=True,
                  labels={"hour": f"Hour ({tz})", metric: "% of the time"})
    fig.update_layout(hovermode="x unified", height=430,
                      legend=dict(orientation="h", y=-0.2))
    st.plotly_chart(fig, width="stretch")
```

Replace with:

```python
    fig = px.line(combined, x="hour", y=metric, color="Dataset", markers=True,
                  color_discrete_map=ui.source_color_map(),
                  labels={"hour": f"Hour ({tz})", metric: "% of the time"})
    fig.update_layout(hovermode="x unified", height=430,
                      legend=dict(orientation="h", y=-0.2))
    ui.chart(fig)
```

**Edit 2.** Calendar charts: empty is always amber, full always sky.

Find:

```python
    fig.add_scatter(x=daily["ts"], y=daily["empty_pct"], name="Empty", mode="lines")
    fig.add_scatter(x=daily["ts"], y=daily["full_pct"], name="Full", mode="lines")
    fig.update_layout(title=ui.SOURCE_LABELS[source], height=280,
                      yaxis_title="% of the time", hovermode="x unified",
                      margin=dict(t=40, b=20))
    st.plotly_chart(fig, width="stretch")
```

Replace with:

```python
    fig.add_scatter(x=daily["ts"], y=daily["empty_pct"], name="Empty", mode="lines",
                    line=dict(color=ui.METRIC_COLORS["empty_pct"]))
    fig.add_scatter(x=daily["ts"], y=daily["full_pct"], name="Full", mode="lines",
                    line=dict(color=ui.METRIC_COLORS["full_pct"]))
    fig.update_layout(title=ui.SOURCE_LABELS[source], height=280,
                      yaxis_title="% of the time", hovermode="x unified",
                      margin=dict(t=40, b=20))
    ui.chart(fig)
```

**Edit 3.** Weekday table: rates as bars.

Find:

```python
    st.dataframe(pd.DataFrame(weekday_rows), width="stretch", hide_index=True)
```

Replace with:

```python
    weekday = pd.DataFrame(weekday_rows)
    st.dataframe(weekday, width="stretch", hide_index=True, column_config=ui.rate_columns(weekday))
```

- [ ] **Step 3: `views/3_Stations.py`**

**Edit 1.** Shorten the metric label — the long one truncated to “EMPTY OR FULL >25% O…”.

Find:

```python
cols[1].metric("Empty or full >25% of the time",
```

Replace with:

```python
cols[1].metric("Bad >25% of time",
```

**Edit 2.** Station table: rates as bars on one scale, reporting coverage as a mint bar out of 100.

Find:

```python
st.dataframe(
    filtered[["station_name", "empty_pct", "full_pct", "bad_pct",
              "capacity", "coverage"]]
    .rename(columns={"station_name": "Station",
                     "empty_pct": "Empty %", "full_pct": "Full %",
                     "bad_pct": "Either %", "capacity": "Capacity",
                     "coverage": "Reported for %"})
    .round(2),
    width="stretch", hide_index=True, height=400)
```

Replace with:

```python
table = (filtered[["station_name", "empty_pct", "full_pct", "bad_pct",
                   "capacity", "coverage"]]
         .rename(columns={"station_name": "Station",
                          "empty_pct": "Empty %", "full_pct": "Full %",
                          "bad_pct": "Either %", "capacity": "Capacity",
                          "coverage": "Reported for %"})
         .round(2))
st.dataframe(
    table, width="stretch", hide_index=True, height=400,
    column_config={
        **ui.rate_columns(table, ("Empty %", "Full %", "Either %"), "%.1f%%"),
        "Reported for %": ui.bar_column("Reported for %", 100, "%.0f%%",
                                        color=ui.MINT),
    })
```

**Edit 3.** Top-20 chart: the shared heat scale instead of Plotly's `Reds` (whose low end is near-white and glares on the dark ground).

Find:

```python
                 color=mode, color_continuous_scale="Reds",
```

Replace with:

```python
                 color=mode, color_continuous_scale=ui.HEAT_SCALE,
```

**Edit 4.** Render through `ui.chart`.

Find:

```python
    fig.update_layout(height=620, yaxis=dict(autorange="reversed"),
                      coloraxis_showscale=False)
    st.plotly_chart(fig, width="stretch")
```

Replace with:

```python
    fig.update_layout(height=620, yaxis=dict(autorange="reversed"),
                      coloraxis_showscale=False)
    ui.chart(fig)
```

**Edit 5.** Station detail chart: metric colours. The trace names are the column names, which are exactly the keys of `ui.METRIC_COLORS`.

Find:

```python
            fig = px.line(hourly, x="hour", y=["empty_pct", "full_pct"],
                          markers=True,
```

Replace with:

```python
            fig = px.line(hourly, x="hour", y=["empty_pct", "full_pct"],
                          markers=True, color_discrete_map=ui.METRIC_COLORS,
```

**Edit 6.** Render through `ui.chart`.

Find:

```python
                              hovermode="x unified")
            st.plotly_chart(fig, width="stretch")
```

Replace with:

```python
                              hovermode="x unified")
            ui.chart(fig)
```

- [ ] **Step 4: `views/5_Era_comparison.py`**

**Edit 1.** Headline table: rates as bars.

Find:

```python
st.dataframe(headline, width="stretch", hide_index=True)
```

Replace with:

```python
st.dataframe(headline, width="stretch", hide_index=True, column_config=ui.rate_columns(headline))
```

**Edit 2.** Headline chart: metric colours instead of two hard-coded hexes.

Find:

```python
             color_discrete_map={"Empty %": "#c0392b", "Full %": "#2874a6"})
fig.update_layout(height=400, yaxis_title="% of the time")
st.plotly_chart(fig, width="stretch")
```

Replace with:

```python
             color_discrete_map={"Empty %": ui.METRIC_COLORS["empty_pct"],
                                 "Full %": ui.METRIC_COLORS["full_pct"]})
fig.update_layout(height=400, yaxis_title="% of the time")
ui.chart(fig)
```

**Edit 3.** Overlay chart: fixed dataset colours.

Find:

```python
                  color="Dataset", markers=True,
                  labels={"hour": "Hour (UTC)", metric: "% of the time"})
    fig.update_layout(height=430, hovermode="x unified",
                      legend=dict(orientation="h", y=-0.2))
    st.plotly_chart(fig, width="stretch")
```

Replace with:

```python
                  color="Dataset", markers=True,
                  color_discrete_map=ui.source_color_map(),
                  labels={"hour": "Hour (UTC)", metric: "% of the time"})
    fig.update_layout(height=430, hovermode="x unified",
                      legend=dict(orientation="h", y=-0.2))
    ui.chart(fig)
```

**Edit 4.** Chronic table: one bar scale shared by every era, so a bar is the same share in each column.

Find:

```python
        st.dataframe(chronic, width="stretch", hide_index=True)
```

Replace with:

```python
        eras = [ui.SOURCE_LABELS[source] for source in tables]
        st.dataframe(chronic, width="stretch", hide_index=True,
                     column_config=ui.rate_columns(chronic, eras, "%.1f%%"))
```

- [ ] **Step 5: Verify nothing was missed**

Run: `grep -n "st.plotly_chart\|Reds\|#c0392b\|#2874a6" views/1_Overview.py views/2_Time_patterns.py views/3_Stations.py views/5_Era_comparison.py`
Expected: no output.

Run: `python -m pytest -q`
Expected: `1 failed, 190 passed`.

- [ ] **Step 6: Look at it** (needs built aggregates)

- Time patterns / Era comparison: archive is sage, Dec 2025 sky, live log mint — the same on both pages. Empty is amber and full is sky wherever they appear.
- Stations: Empty/Full/Either columns are amber/sky/red bars on one scale; "Reported for %" is a mint bar. The Top 20 chart runs mint → amber → red.
- Chart text is IBM Plex Sans and titles are Fraunces.

- [ ] **Step 7: Commit**

```bash
git add views/1_Overview.py views/2_Time_patterns.py views/3_Stations.py views/5_Era_comparison.py
git commit -m "feat(ui): consistent dataset and metric colours; rates as bars in tables"
```

---

### Task 6: The failure map

**Files:**
- Modify: `views/4_Map.py`

- [ ] **Step 1: Edit `views/4_Map.py`**

**Edit 1.** Colour the dots from the shared ramp.

Find:

```python
stations["r"] = (255 * share).astype(int)
stations["g"] = (200 * (1 - share)).astype(int)
stations["b"] = 60
stations["radius"]
```

Replace with:

```python
stations[["r", "g", "b"]] = ui.heat_columns(share)
stations["radius"]
```

**Edit 2.** Outline the dots, centre the view on the data instead of a hard-coded point, make the map taller, and put a legend under it.

Find:

```python
st.caption(
    f"Colour is the {metric.replace('_pct', '')} rate — red is worse, scaled to "
    f"the 95th percentile ({ceiling:.1f}%). Circle size is station capacity."
)

st.pydeck_chart(pdk.Deck(
    layers=[pdk.Layer(
        "ScatterplotLayer", data=stations,
        get_position="[lon, lat]", get_fill_color="[r, g, b, 180]",
        get_radius="radius", pickable=True, radius_min_pixels=3,
        radius_max_pixels=40)],
    initial_view_state=pdk.ViewState(latitude=48.8566, longitude=2.3522,
                                     zoom=11, pitch=0),
    tooltip={"text": "{label}\n{value}%  ({obs} obs)"},
    map_style=None,
))
```

Replace with:

```python
rate = {"empty_pct": "empty", "full_pct": "full", "bad_pct": "empty-or-full"}[metric]
st.caption(
    f"Colour is the {rate} rate, capped at the 95th percentile so one outlier "
    "cannot wash the map out. Circle size is station capacity."
)

st.pydeck_chart(pdk.Deck(
    layers=[pdk.Layer(
        "ScatterplotLayer", data=stations,
        get_position="[lon, lat]", get_fill_color="[r, g, b, 200]",
        get_radius="radius", pickable=True, radius_min_pixels=3,
        radius_max_pixels=40,
        # An ink outline keeps overlapping stations readable as separate dots.
        stroked=True, get_line_color=[14, 20, 19, 220], line_width_min_pixels=1)],
    initial_view_state=pdk.ViewState(latitude=float(stations["lat"].mean()),
                                     longitude=float(stations["lon"].mean()),
                                     zoom=12.4, pitch=0),
    tooltip={"text": "{label}\n{value}%  ({obs} obs)"},
    map_style=None,
), height=560)
ui.heat_legend("0%", f"{ceiling:.1f}% or worse", f"{rate} rate")
```

**Edit 3.** Scatter: the shared heat scale.

Find:

```python
            size="capacity", trendline="ols", color=metric,
            color_continuous_scale="Reds",
```

Replace with:

```python
            size="capacity", trendline="ols", color=metric,
            color_continuous_scale=ui.HEAT_SCALE,
```

**Edit 4.** Render through `ui.chart`.

Find:

```python
        fig.update_layout(height=440, coloraxis_showscale=False)
        st.plotly_chart(fig, width="stretch")
```

Replace with:

```python
        fig.update_layout(height=440, coloraxis_showscale=False)
        ui.chart(fig)
```

**Edit 5.** Quartile table: rates as bars.

Find:

```python
        st.dataframe(summary.rename(columns={
            "band": "Elevation band (m)", "stations": "Stations",
            "mean_elevation": "Mean elevation (m)",
            "empty_pct": "Empty %", "full_pct": "Full %"}),
            width="stretch", hide_index=True)
```

Replace with:

```python
        summary = summary.rename(columns={
            "band": "Elevation band (m)", "stations": "Stations",
            "mean_elevation": "Mean elevation (m)",
            "empty_pct": "Empty %", "full_pct": "Full %"})
        st.dataframe(summary, width="stretch", hide_index=True, column_config=ui.rate_columns(summary))
```

**Edit 6.** 3D view: centre on the data too.

Find:

```python
            initial_view_state=pdk.ViewState(latitude=48.8566, longitude=2.3522,
                                             zoom=11, pitch=50, bearing=15),
```

Replace with:

```python
            initial_view_state=pdk.ViewState(latitude=float(joined["lat"].mean()),
                                             longitude=float(joined["lon"].mean()),
                                             zoom=12, pitch=50, bearing=15),
```

- [ ] **Step 2: Verify**

Run: `grep -n "st.plotly_chart\|Reds\|255 \* share" views/4_Map.py`
Expected: no output.

Run: `python -m pytest -q`
Expected: `1 failed, 190 passed`.

- [ ] **Step 3: Look at it** (needs built aggregates)

Dots run mint → amber → red with a thin dark outline, the map opens centred on the stations, and a gradient legend beneath it reads `0%` … `<rate> RATE` … `<p95>% OR WORSE`. The map has a rounded ink border.

- [ ] **Step 4: Commit**

```bash
git add views/4_Map.py
git commit -m "feat(ui): failure map on the shared heat ramp, with a legend"
```

---

### Task 7: The morning round

**Files:**
- Modify: `views/6_Broken_bikes.py`

- [ ] **Step 1: Edit `views/6_Broken_bikes.py`**

**Edit 1.** The round: whole-minute idle times, the two component signals as amber bars, the score as a red bar.

Find:

```python
st.dataframe(table.round(3), width="stretch", hide_index=True, height=440)
```

Replace with:

```python
st.dataframe(
    table.round(3), width="stretch", hide_index=True, height=440,
    column_config={
        "Idle (min)": st.column_config.NumberColumn("Idle (min)", format="%.0f"),
        "Staleness": ui.bar_column("Staleness", 1, "%.2f", color=ui.AMBER),
        "Gap score": ui.bar_column("Gap score", 1, "%.2f", color=ui.AMBER),
        "Score": ui.bar_column("Score", table["Score"].max(), "%.2f"),
    })
```

**Edit 2.** Field-walk metrics: `n=10` is not a change, so drop the delta arrow and its green tint. Shorter labels so they do not truncate.

Find:

```python
            cells[0].metric("Ranked stations with a fault",
                            f"{outcome['top_hit_rate']:.0%}",
                            f"n={outcome['n_top']}")
            cells[1].metric("Controls with a fault",
                            f"{outcome['control_hit_rate']:.0%}",
                            f"n={outcome['n_control']}")
```

Replace with:

```python
            cells[0].metric("Ranked, with a fault",
                            f"{outcome['top_hit_rate']:.0%}",
                            f"n={outcome['n_top']}",
                            delta_color="off", delta_arrow="off")
            cells[1].metric("Controls, with a fault",
                            f"{outcome['control_hit_rate']:.0%}",
                            f"n={outcome['n_control']}",
                            delta_color="off", delta_arrow="off")
```

**Edit 3.** Round map: shared ramp, outlined dots, a closer default zoom and a legend.

Find:

```python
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
```

Replace with:

```python
    mappable[["r", "g", "b"]] = ui.heat_columns(share)
    mappable["radius"] = 60 + 240 * share
    st.pydeck_chart(pdk.Deck(
        layers=[pdk.Layer("ScatterplotLayer", data=mappable,
                          get_position="[lon, lat]",
                          get_fill_color="[r, g, b, 200]", get_radius="radius",
                          pickable=True, radius_min_pixels=4,
                          stroked=True, get_line_color=[14, 20, 19, 220],
                          line_width_min_pixels=1)],
        initial_view_state=pdk.ViewState(
            latitude=float(mappable["lat"].mean()),
            longitude=float(mappable["lon"].mean()), zoom=12.4),
        tooltip={"text": "{station_name}\nscore {score}\ngap {gap}"},
        map_style=None))
    ui.heat_legend("lowest on the round", "highest", "score")
```

**Edit 4.** Render the validation chart through `ui.chart`.

Find:

```python
    fig.update_layout(height=380, showlegend=False)
    st.plotly_chart(fig, width="stretch")
```

Replace with:

```python
    fig.update_layout(height=380, showlegend=False)
    ui.chart(fig)
```

- [ ] **Step 2: Verify**

Run: `grep -n "st.plotly_chart\|255 \* share" views/6_Broken_bikes.py`
Expected: no output.

Run: `python -m pytest -q`
Expected: `1 failed, 190 passed`.

- [ ] **Step 3: Look at it**

Open `http://localhost:8501/Broken_bikes`. The round table shows Staleness and Gap score as amber bars, Score as a red bar, idle time in whole minutes. The map below the field-walk pack uses the ramp and has a legend.

- [ ] **Step 4: Commit**

```bash
git add views/6_Broken_bikes.py
git commit -m "feat(ui): morning round — signals as bars, round map on the shared ramp"
```

---

### Task 8: The live map as a dispatch board

**Files:**
- Modify: `views/7_Live_map.py`

All seven edits are inside `render_live()` except the last, which is in the "How this is calculated" expander. The flagging logic (`flagged`, `out_of_service`, `expected_broken`) is not touched.

- [ ] **Step 1: Edit `views/7_Live_map.py`**

**Edit 1.** Headline metrics: no delta arrows, and a label that fits the card.

Find:

```python
    cols[0].metric("Flagged to visit", f"{len(flagged_df)}",
                   f"≥{confidence:.0%} · held ≥{int(min_persist)} polls",
                   delta_color="off")
    cols[1].metric(
        "Confidence-weighted units", f"{expected_broken}",
```

Replace with:

```python
    cols[0].metric("Flagged to visit", f"{len(flagged_df)}",
                   f"≥{confidence:.0%} · held ≥{int(min_persist)} polls",
                   delta_color="off", delta_arrow="off")
    cols[1].metric(
        "Weighted units", f"{expected_broken}",
```

**Edit 2.** Same row: “As of” showed `01 Oct 1…` because the full timestamp did not fit. Put the time in the value and the date beneath it.

Find:

```python
        cols[2].metric("Top suspect", f"{worst['likelihood']:.0%}",
                       worst["station_name"], delta_color="off")
    else:
        cols[2].metric("Top suspect", "—", "none above the bar", delta_color="off")
    cols[3].metric("As of", pd.Timestamp(as_of).strftime("%d %b %H:%M UTC"))
```

Replace with:

```python
        cols[2].metric("Top suspect", f"{worst['likelihood']:.0%}",
                       worst["station_name"], delta_color="off",
                       delta_arrow="off")
    else:
        cols[2].metric("Top suspect", "—", "none above the bar",
                       delta_color="off", delta_arrow="off")
    cols[3].metric("As of", pd.Timestamp(as_of).strftime("%H:%M"),
                   pd.Timestamp(as_of).strftime("%d %b · UTC"),
                   delta_color="off", delta_arrow="off")
```

**Edit 3.** Update the comment for the new marker styling.

Find:

```python
    # Flagged = hot (colour by likelihood, size by unrentable count); renting but
    # unflagged = dim context; out of service = grey.
```

Replace with:

```python
    # Flagged = hot (colour by likelihood, size by unrentable count, a pale ring
    # so it lifts off the basemap); renting but unflagged = dim context; out of
    # service = a hollow grey ring.
```

**Edit 4.** Marker colours: the shared ramp for flagged stations with a pale ring so they lift off the basemap; visible (not 22%-alpha) context dots; a hollow ring for out-of-service stands.

Find:

```python
    cf["r"] = (255 * share).astype(int)
    cf["g"] = (180 * (1 - share)).astype(int)
    cf["b"] = 70
    cf["a"] = (70 + 150 * share).astype(int)
    cf["radius"] = 24 + 28 * cf["broken_estimate"].clip(upper=8)
    dim = (~out_of_service) & (~flagged)
    cf.loc[dim, ["r", "g", "b", "a"]] = [86, 112, 104, 55]
    cf.loc[dim, "radius"] = 14
    cf.loc[out_of_service, ["r", "g", "b", "a"]] = [130, 130, 130, 95]
    cf.loc[out_of_service, "radius"] = 15
```

Replace with:

```python
    cf[["r", "g", "b"]] = ui.heat_columns(share)
    cf["a"] = 215
    cf[["lr", "lg", "lb", "la"]] = [234, 237, 232, 235]
    cf["radius"] = 24 + 28 * cf["broken_estimate"].clip(upper=8)
    dim = (~out_of_service) & (~flagged)
    cf.loc[dim, ["r", "g", "b", "a"]] = [86, 112, 104, 120]
    cf.loc[dim, ["lr", "lg", "lb", "la"]] = [147, 160, 154, 190]
    cf.loc[dim, "radius"] = 14
    cf.loc[out_of_service, ["r", "g", "b", "a"]] = [130, 130, 130, 35]
    cf.loc[out_of_service, ["lr", "lg", "lb", "la"]] = [147, 160, 154, 210]
    cf.loc[out_of_service, "radius"] = 15
```

**Edit 5.** Tell the layer to draw the rings.

Find:

```python
            get_fill_color="[r, g, b, a]", get_radius="radius",
            pickable=True, radius_min_pixels=4, radius_max_pixels=44)],
```

Replace with:

```python
            get_fill_color="[r, g, b, a]", get_radius="radius",
            stroked=True, get_line_color="[lr, lg, lb, la]",
            line_width_min_pixels=1.5,
            pickable=True, radius_min_pixels=4, radius_max_pixels=44)],
```

**Edit 6.** Layout: the map used to sit in the middle of two empty columns. Give that space to the list a dispatcher reads off — the flagged stations, or, when nothing clears the bar, an honestly-labelled watch list. This also replaces the deprecated `use_container_width` (it logs a warning on every refresh).

Find:

```python
    # The focus box is ~1.3 km square; a full-width map stretches it into a thin
    # strip and the cluster becomes unreadable. Keep the map in a centred,
    # near-square column and zoom in so the box fills it.
    _, mid, _ = st.columns([1, 2, 1])
    with mid:
        st.pydeck_chart(deck, use_container_width=True, height=620)
    dead_n = int(out_of_service.sum())
```

Replace with:

```python
    # The focus box is ~1.3 km square; a full-width map stretches it into a thin
    # strip and the cluster becomes unreadable. Keep the map in a near-square
    # column and give the rest of the row to the list a dispatcher reads off.
    map_col, queue_col = st.columns(2, gap="large")
    with map_col:
        st.pydeck_chart(deck, width="stretch", height=520)
        ui.heat_legend("0 · healthy", "suspect · 1", "suspicion L")
    with queue_col:
        if flagged_df.empty:
            st.markdown("#### Watch list")
            st.caption("Nothing clears the bar right now. These are the renting "
                       "stations closest to it — not flagged, not counted.")
            queue = cf[~out_of_service]
        else:
            st.markdown("#### Dispatch queue")
            st.caption("Flagged stations, most suspect first.")
            queue = cf[flagged]
        queue = queue.sort_values("likelihood", ascending=False).head(10)
        st.dataframe(
            queue[["station_name", "pct", "broken_estimate"]]
            .rename(columns={"station_name": "Station", "pct": "Suspicion",
                             "broken_estimate": "Units"}),
            width="stretch", hide_index=True,
            column_config={
                "Suspicion": ui.bar_column("Suspicion", 100, "%d%%"),
                "Units": st.column_config.NumberColumn(
                    "Units", width="small",
                    help="Estimated unrentable units: a broken bike or a "
                         "dead dock."),
            })
    dead_n = int(out_of_service.sum())
```

**Edit 7.** The methodology legend: use the shared helper instead of a hand-written gradient that no longer matches the map.

Find:

```python
    st.markdown(
        '<div style="margin:.1rem 0 .5rem">'
        '<div style="height:13px;border-radius:7px;box-shadow:inset 0 0 0 1px var(--line);'
        'background:linear-gradient(90deg, rgb(0,180,70), rgb(128,90,70), rgb(255,0,70))"></div>'
        '<div style="display:flex;justify-content:space-between;font-family:var(--mono);'
        'font-size:.66rem;letter-spacing:.14em;text-transform:uppercase;color:var(--muted);'
        'margin-top:.35rem"><span>0 · healthy</span><span>colour = likelihood L</span>'
        '<span>suspect · 1</span></div></div>',
        unsafe_allow_html=True)
```

Replace with:

```python
    ui.heat_legend("0 · healthy", "suspect · 1", "colour = likelihood L")
```

- [ ] **Step 2: Verify**

Run: `grep -n "use_container_width\|rgb(0,180,70)\|255 \* share" views/7_Live_map.py`
Expected: no output.

Run: `python -m pytest -q`
Expected: `1 failed, 190 passed`.

- [ ] **Step 3: Look at it**

Open `http://localhost:8501/Live_map`:

- Four metric cards with no ↑ arrows; "As of" reads like `12:07` over `01 Oct · UTC`.
- Map on the left half: unflagged renting stations are clearly visible sage dots with a pale ring; flagged ones are large ramp-coloured discs with a near-white ring; out-of-service stands are hollow grey rings.
- Right half: **Dispatch queue** listing flagged stations with a red Suspicion bar and Units. Raise the confidence slider to `1.00`: the heading becomes **Watch list** with the caption saying nothing is flagged, and "Flagged to visit" reads `0` — the list and the metric must never disagree.
- After a minute, `streamlit.log` has no new `Please replace use_container_width` lines.

- [ ] **Step 4: Commit**

```bash
git add views/7_Live_map.py
git commit -m "feat(ui): live map as a dispatch board — visible context, queue beside the map"
```

---

### Task 9: Document the conventions

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Add a section**

Insert immediately before the `## Known limitation: colliding station names` heading:

```markdown
## Look and feel

Every colour and font lives in `velib/ui.py` (plus `.streamlit/config.toml` for
the canvas-drawn tables). Views never hard-code a hex; they use:

- **Heat ramp** — `ui.heat_columns(share)` for map dots, `ui.HEAT_SCALE` for
  Plotly continuous colour, `ui.heat_legend(low, high, title)` for the bar under
  a map. Mint → amber → red.
- **Metrics** — `ui.METRIC_COLORS`: empty is amber, full is sky, either is red.
- **Datasets** — `ui.SOURCE_COLORS` / `ui.source_color_map()`: the archive is
  sage, Dec 2025 sky, the live log mint.
- **Tables** — `ui.rate_columns(frame)` and `ui.bar_column(label, ceiling)`.
- **Charts** — `ui.chart(fig)`, never `st.plotly_chart` directly: Streamlit's
  default chart theme would repaint the template.

Views live in `views/` and are registered, grouped and titled in `app.py`. The
directory is deliberately not called `pages/`: with that name Streamlit serves a
deep link on a freshly started server without running `app.py`, and the grouped
navigation disappears.
```

- [ ] **Step 2: Final check across the app**

Run: `grep -rn "st.plotly_chart\|use_container_width\|\"Reds\"" app.py views`
Expected: no output.

Run: `python -m pytest -q`
Expected: `1 failed, 190 passed`.

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs: the colour, table and navigation conventions"
```

---

## Out of scope

- The basemap. `map_style=None` gives Streamlit's stock dark tiles, whose roads are slightly violet against the ink-green ground. A custom style needs a hosted style JSON or a Mapbox token.
- A light theme.
- Emoji `page_icon`s (browser-tab favicons) are left as they are.
- Plotly's mode bar stays, so charts can still be exported as PNG for the report.
