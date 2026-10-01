# Live Map as a Decision Tool Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the live broken-bike map from a browse-everything gradient into a dispatch tool — flag only stations we are confident about *and* whose fault has persisted, headline an uncertainty-discounted count, and cite where the maths comes from.

**Architecture:** Add a **persistence** signal to `detect.certainty_frame` (how many consecutive recent polls a station has held a dock gap). The page gains two controls — a **confidence threshold** τ and a **minimum persistence** K — and only stations that are renting, above τ, and persistent are *flagged* (hot on the map, counted, named); everything else is dimmed context. The headline becomes **expected broken units** `Σ L·max(g,0)` over the flagged set, which discounts each station by its own confidence. The methodology panel gains citations with Wikipedia/DOI links.

**Tech Stack:** Python 3, pandas, Streamlit 1.64 (`st.slider`, `st.number_input`, `st.latex`), pydeck, pytest. Venv at `velib-explorer/.venv`.

---

## Why (the problem this fixes)

The map currently colours *every* station by likelihood and headlines a raw "44 unrentable units" that sums low-confidence noise. A 64%-likely station is not actionable, and a one-poll dip (a rebalancing van, a momentary mis-report) looks identical to a standing fault. A dispatcher needs: **which stations, right now, am I confident enough to send someone to — and how many units are really likely broken.**

Three moves (all in this plan):
1. **Confidence threshold τ** — flag only `likelihood ≥ τ` (default 0.75). Below τ is dimmed to context, not counted.
2. **Persistence filter K** — flag only if the dock gap has held for `≥ K` consecutive polls (default 3 ≈ 3 min at the 60 s cadence). Transients clear; standing faults survive.
3. **Honest headline** — `expected broken units = Σ L·max(g,0)` over flagged stations, so a 64%-likely gap of 4 contributes ~2.6, not 4.

Plus: **cite the equations** (Poisson/exponential staleness → Kaspi–Raviv–Tzur 2016; empirical-Bayes turnover; precision@k validation) with links.

`L` remains a **relative suspicion index, not a calibrated probability**, and is unvalidated on Paris — τ is a tuning knob, not a probability cutoff. The methodology must keep saying so.

---

## File Structure

- `velib-explorer/velib/detect.py` — **modify.** Add `gap_persistence(snapshots)`; add a `persistence` column to `certainty_frame`; extend `CERTAINTY_COLUMNS`.
- `velib-explorer/tests/test_detect.py` — **modify.** Tests for `gap_persistence` and the `certainty_frame` column.
- `velib-explorer/pages/7_Live_map.py` — **modify.** Threshold + persistence controls, flagged logic, decision headline, map styling, tooltip, legend (Task 2); citations in the methodology panel (Task 3).
- `velib-explorer/README.md` — **modify.** Document the decision-tool behaviour.
- `docs/broken-bike-detector-build-log.md` — **modify.** Record the ruling.

All commands assume `cd velib-explorer && . .venv/bin/activate`.

---

## Task 1: Persistence signal in the detector

**Files:**
- Modify: `velib-explorer/velib/detect.py`
- Test: `velib-explorer/tests/test_detect.py`

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_detect.py` (it already imports `detect, feeds, rentals`, `pandas as pd`, `pytest`, and defines `snap`, `frame`, `T0`). Note `snap(offset_min, bikes, docks, capacity=20, station="1")` and gap = `capacity - bikes - docks`:

```python
def test_gap_persistence_counts_the_trailing_run():
    # oldest poll has no gap (20-5-15=0); the last two do (20-5-10=5)
    snaps = frame([snap(0, bikes=5, docks=15, capacity=20, station="1"),
                   snap(1, bikes=5, docks=10, capacity=20, station="1"),
                   snap(2, bikes=6, docks=9, capacity=20, station="1")])
    pers = detect.gap_persistence(snaps)
    assert pers["1"] == 2


def test_gap_persistence_is_zero_when_latest_poll_has_no_gap():
    snaps = frame([snap(0, bikes=5, docks=10, capacity=20, station="1"),   # gap 5
                   snap(1, bikes=5, docks=15, capacity=20, station="1")])  # gap 0
    assert detect.gap_persistence(snaps)["1"] == 0


def test_certainty_frame_carries_persistence():
    snaps = frame([snap(0, bikes=5, docks=10, capacity=20, station="1"),
                   snap(1, bikes=5, docks=10, capacity=20, station="1")])
    cf = detect.certainty_frame(snaps, rentals.infer_events(snaps), {})
    assert "persistence" in cf.columns
    assert int(cf.iloc[0]["persistence"]) == 2


def test_certainty_frame_persistence_respects_as_of():
    snaps = frame([snap(0, bikes=5, docks=10, capacity=20, station="1"),
                   snap(1, bikes=5, docks=10, capacity=20, station="1"),
                   snap(2, bikes=5, docks=10, capacity=20, station="1")])
    cf = detect.certainty_frame(snaps, rentals.infer_events(snaps), {}, as_of=T0)
    assert int(cf.iloc[0]["persistence"]) == 1   # only the first poll is <= T0
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `python3 -m pytest tests/test_detect.py -k "persistence" -v`
Expected: FAIL — `AttributeError: module 'velib.detect' has no attribute 'gap_persistence'`.

- [ ] **Step 3: Add `gap_persistence` and extend `CERTAINTY_COLUMNS`**

In `velib/detect.py`, change the `CERTAINTY_COLUMNS` line from:
```python
CERTAINTY_COLUMNS = RANKING_COLUMNS + ("likelihood", "broken_estimate")
```
to:
```python
CERTAINTY_COLUMNS = RANKING_COLUMNS + ("likelihood", "broken_estimate", "persistence")
```

Add this function immediately after `dock_gap` (search for `def dock_gap` and place the new function after its `return` block):
```python
def gap_persistence(snapshots):
    """For each station, how many of the most-recent *consecutive* polls carried a
    dock gap (capacity - bikes - free docks >= 1).

    This is the debounce that separates a standing fault from noise: a rebalancing
    van or a one-poll mis-report scores 1, a bike that has been stuck unrentable
    for ten polls scores 10, and a station whose latest poll is clean scores 0.
    Returns a Series indexed by station_id.
    """
    if snapshots.empty:
        return pd.Series(dtype="int64")
    runs = {}
    for station_id, group in snapshots.sort_values("ts").groupby("station_id"):
        gap = (group["capacity"].astype("Float64")
               - group["bikes"].astype("Float64")
               - group["docks_free"].astype("Float64")).fillna(0)
        run = 0
        for value in reversed(gap.tolist()):
            if value >= 1:
                run += 1
            else:
                break
        runs[station_id] = run
    return pd.Series(runs, name="persistence")
```

- [ ] **Step 4: Add the `persistence` column to `certainty_frame`**

In `velib/detect.py`, in `certainty_frame`, change the final lines from:
```python
    ranked["broken_estimate"] = (ranked["gap"].astype("Float64").fillna(0)
                                 .clip(lower=0).astype(int))
    return ranked[list(CERTAINTY_COLUMNS)]
```
to:
```python
    ranked["broken_estimate"] = (ranked["gap"].astype("Float64").fillna(0)
                                 .clip(lower=0).astype(int))
    # persistence uses the same as_of-filtered snapshots, so scrubbing back in
    # time also rewinds how long each fault had persisted by then.
    pers = gap_persistence(snapshots)
    ranked["persistence"] = ranked["station_id"].map(pers).fillna(0).astype(int)
    return ranked[list(CERTAINTY_COLUMNS)]
```

- [ ] **Step 5: Run the tests to verify they pass**

Run: `python3 -m pytest tests/test_detect.py -k "persistence" -v`
Expected: PASS (4 tests).

- [ ] **Step 6: Run the whole detect suite (guards the disabled-label rule and schema)**

Run: `python3 -m pytest tests/test_detect.py -q`
Expected: PASS — including `test_ranking_never_reads_the_disabled_labels` and `test_certainty_frame_empty_input_has_the_columns` (the empty-frame test now expects the extra `persistence` column automatically, because it asserts against `CERTAINTY_COLUMNS`).

- [ ] **Step 7: Commit**

```bash
git add velib/detect.py tests/test_detect.py
git commit -m "feat(detector): persistence signal — consecutive polls a dock gap has held"
```

---

## Task 2: Make the live map a decision tool

**Files:**
- Modify: `velib-explorer/pages/7_Live_map.py`

No unit test (Streamlit page). Verify with `python3 -c "import ast; ast.parse(open('pages/7_Live_map.py').read()); print('ok')"` and the live smoke in Task 4.

- [ ] **Step 1: Add the confidence and persistence controls to the sidebar**

In `pages/7_Live_map.py`, replace this block:
```python
weight_gap = st.sidebar.slider(
    "Weight on the dock gap (vs Kaspi staleness)", 0.0, 1.0, 0.5, 0.05,
    key="live_weight")
follow_live = st.sidebar.checkbox("Follow live (latest poll)", value=True,
                                  key="live_follow")
```
with:
```python
weight_gap = st.sidebar.slider(
    "Weight on the dock gap (vs Kaspi staleness)", 0.0, 1.0, 0.5, 0.05,
    key="live_weight")
confidence = st.sidebar.slider(
    "Confidence to flag a station", 0.0, 1.0, 0.75, 0.05, format="%.2f",
    key="live_tau",
    help="Only stations at least this suspicious are flagged to visit and "
         "counted. L is a relative suspicion index, not a probability, so this "
         "is a tuning knob — raise it until the flagged set is worth a trip.")
min_persist = st.sidebar.number_input(
    "...and the gap held for at least (polls)", 1, 20, 3, 1, key="live_persist",
    help="A dock gap must survive this many consecutive polls (~1 min each) "
         "before a station is flagged, so rebalancing vans and one-off "
         "mis-reports don't trigger it.")
follow_live = st.sidebar.checkbox("Follow live (latest poll)", value=True,
                                  key="live_follow")
```

- [ ] **Step 2: Replace the metrics + map-styling block with the flagged-set logic**

In `render_live`, replace this block (from the `# A station that is not renting` comment through `cf.loc[out_of_service, "radius"] = 18`):
```python
    # A station that is not renting is out of service: its dock gap is far more
    # likely dead docks than broken bikes, and its "staleness" is just emptiness,
    # not evidence. Separate it out, grey it on the map, and keep it out of the
    # suspicion totals — mirroring rank_stations, which drops such stations too.
    out_of_service = cf["flags"].fillna("").str.contains("not_renting")
    live = cf[~out_of_service]
    dead_n = int(out_of_service.sum())

    total_unrentable = int(live["broken_estimate"].sum())
    cols = st.columns(4)
    cols[0].metric("Stations renting", f"{len(live)}",
                   f"{dead_n} out of service" if dead_n else None,
                   delta_color="off")
    cols[1].metric("Est. unrentable units (bike or dock)", f"{total_unrentable}")
    if not live.empty:
        worst = live.loc[live["likelihood"].idxmax()]
        cols[2].metric("Most-suspect station", f"{worst['likelihood']:.0%}",
                       worst["station_name"], delta_color="off")
    else:
        cols[2].metric("Most-suspect station", "—", "no renting stations",
                       delta_color="off")
    cols[3].metric("As of", pd.Timestamp(as_of).strftime("%d %b %H:%M UTC"))

    # Colour: faint green (unsuspicious) -> hot red (suspect), by likelihood.
    # Size: the estimated unrentable-unit count. Out-of-service stations are grey.
    share = cf["likelihood"].clip(0.0, 1.0)
    cf["pct"] = (share * 100).round(0).astype(int)
    cf["idle_min"] = cf["idle_minutes"].round(0).astype(int)
    cf["r"] = (255 * share).astype(int)
    cf["g"] = (180 * (1 - share)).astype(int)
    cf["b"] = 70
    cf["a"] = (40 + 180 * share).astype(int)
    cf["radius"] = 24 + 28 * cf["broken_estimate"].clip(upper=8)
    cf.loc[out_of_service, ["r", "g", "b", "a"]] = [130, 130, 130, 110]
    cf.loc[out_of_service, "radius"] = 18
```
with:
```python
    # Out of service (not renting): the dock gap is near-certainly dead docks and
    # the staleness is just emptiness, not evidence. Greyed, and never flagged.
    out_of_service = cf["flags"].fillna("").str.contains("not_renting")

    # Flag only what is actionable: renting, confident enough (likelihood >= the
    # confidence bar), and persistent (a gap held for >= min_persist polls, so a
    # rebalancing van or a one-poll blip does not count).
    flagged = ((~out_of_service)
               & (cf["likelihood"] >= confidence)
               & (cf["persistence"] >= min_persist))
    cf["is_flagged"] = flagged
    flagged_df = cf[flagged]

    # Honest headline: discount each station by its own confidence, so a
    # 64%-likely gap of 4 counts as ~2.6 expected broken units, not 4.
    expected_broken = int(round(
        (flagged_df["likelihood"] * flagged_df["broken_estimate"]).sum()))

    cols = st.columns(4)
    cols[0].metric("Flagged to visit", f"{len(flagged_df)}",
                   f"≥{confidence:.0%} · held ≥{int(min_persist)} polls",
                   delta_color="off")
    cols[1].metric("Expected broken units", f"{expected_broken}")
    if not flagged_df.empty:
        worst = flagged_df.loc[flagged_df["likelihood"].idxmax()]
        cols[2].metric("Top suspect", f"{worst['likelihood']:.0%}",
                       worst["station_name"], delta_color="off")
    else:
        cols[2].metric("Top suspect", "—", "none above the bar", delta_color="off")
    cols[3].metric("As of", pd.Timestamp(as_of).strftime("%d %b %H:%M UTC"))

    # Flagged = hot (colour by likelihood, size by unrentable count); renting but
    # unflagged = dim context; out of service = grey.
    share = cf["likelihood"].clip(0.0, 1.0)
    cf["pct"] = (share * 100).round(0).astype(int)
    cf["idle_min"] = cf["idle_minutes"].round(0).astype(int)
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

- [ ] **Step 3: Update the tooltip to show persistence and the flag state**

In `render_live`, replace the `_tip` function:
```python
    def _tip(row):
        if "not_renting" in (row["flags"] or ""):
            return (f"{row['station_name']}\nOUT OF SERVICE (not renting)\n"
                    f"~{row['broken_estimate']} unrentable docks\n"
                    f"{row['bikes']} bikes / {row['capacity']} docks")
        extra = f"\n⚑ {row['flags']}" if row["flags"] else ""
        return (f"{row['station_name']}\nsuspicion {row['pct']}%\n"
                f"~{row['broken_estimate']} unrentable (broken bike or dock)\n"
                f"idle {row['idle_min']} min · turnover ≈{row['rate_per_hour']:.1f}/hr\n"
                f"→ ≈{row['expected_rentals']:.1f} rentals expected in that gap, 0 seen\n"
                f"{row['bikes']} bikes / {row['capacity']} docks{extra}")
```
with:
```python
    def _tip(row):
        if "not_renting" in (row["flags"] or ""):
            return (f"{row['station_name']}\nOUT OF SERVICE (not renting)\n"
                    f"~{row['broken_estimate']} unrentable docks\n"
                    f"{row['bikes']} bikes / {row['capacity']} docks")
        head = "● FLAGGED" if row["is_flagged"] else "· below the bar"
        extra = f"\n⚑ {row['flags']}" if row["flags"] else ""
        return (f"{row['station_name']}  [{head}]\nsuspicion {row['pct']}%\n"
                f"~{row['broken_estimate']} unrentable (broken bike or dock)\n"
                f"held {int(row['persistence'])} polls · idle {row['idle_min']} min\n"
                f"turnover ≈{row['rate_per_hour']:.1f}/hr → "
                f"≈{row['expected_rentals']:.1f} expected, 0 seen\n"
                f"{row['bikes']} bikes / {row['capacity']} docks{extra}")
```

- [ ] **Step 4: Replace the grey-only caption with a full legend**

In `render_live`, replace:
```python
    if dead_n:
        st.caption(f"Grey = {dead_n} station(s) not renting (out of service), "
                   "excluded from the suspicion totals.")
```
with:
```python
    dead_n = int(out_of_service.sum())
    st.caption(
        f"● Hot = flagged ({len(flagged_df)} ≥{confidence:.0%} with a gap held "
        f"≥{int(min_persist)} polls, sized by unrentable units). · Dim = renting "
        f"but below the bar. Grey = {dead_n} out of service.")
```

- [ ] **Step 5: Syntax-check the page**

Run: `python3 -c "import ast; ast.parse(open('pages/7_Live_map.py').read()); print('ok')"`
Expected: `ok`.

- [ ] **Step 6: Commit**

```bash
git add pages/7_Live_map.py
git commit -m "feat(ui): live map as a dispatch tool — confidence + persistence flagging"
```

---

## Task 3: Cite the equations in the methodology panel

**Files:**
- Modify: `velib-explorer/pages/7_Live_map.py`

- [ ] **Step 1: Add a sourced "where the method comes from" block**

In `pages/7_Live_map.py`, inside the `with st.expander("How this is calculated", ...)` block, replace the final caption:
```python
    st.caption("L is a relative suspicion index, not a calibrated probability, and "
               "cannot be validated on Paris (Vélib' publishes no disabled-bike "
               "counts). The Broken-bikes page scores the method on Lyon, the only "
               "city with ground-truth labels.")
```
with:
```python
    st.markdown("**Where the method comes from**")
    st.markdown(
        "- **Staleness** $s=1-e^{-\\mu t}$ is the probability of at least one "
        "arrival in a [Poisson process]"
        "(https://en.wikipedia.org/wiki/Poisson_point_process) of rate $\\mu$ "
        "over time $t$ — equivalently the CDF of the [exponential distribution]"
        "(https://en.wikipedia.org/wiki/Exponential_distribution). Applied to "
        "spotting unusable shared bikes by Kaspi, Raviv & Tzur (2016), *Detection "
        "of unusable bicycles in bike-sharing systems*, Omega 65:10–16 "
        "([doi:10.1016/j.omega.2015.12.001]"
        "(https://doi.org/10.1016/j.omega.2015.12.001)).\n"
        "- **Turnover** $\\mu$ is an [empirical-Bayes]"
        "(https://en.wikipedia.org/wiki/Empirical_Bayes_method) estimate, each "
        "station-hour shrunk toward the network mean "
        "$\\mu=\\tfrac{r+\\alpha\\bar\\mu}{h+\\alpha}$ (rentals $r$, exposure "
        "hours $h$, prior weight $\\alpha$) — a [shrinkage estimator]"
        "(https://en.wikipedia.org/wiki/Shrinkage_%28statistics%29).\n"
        "- **Validation** uses [precision@k]"
        "(https://en.wikipedia.org/wiki/Evaluation_measures_%28information_retrieval%29) "
        "against Lyon's published disabled-bike counts, read as lift over a random "
        "baseline.\n"
        "- **Dock gap**, the **blend weight** $w$, and the **persistence** filter "
        "are our own heuristics — no external source, and on Paris no way to "
        "validate them.")
    st.caption("L is a relative suspicion index, not a calibrated probability, and "
               "cannot be validated on Paris (Vélib' publishes no disabled-bike "
               "counts). The Broken-bikes page scores the method on Lyon, the only "
               "city with ground-truth labels.")
```

(The Wikipedia URLs with parentheses are percent-encoded — `%28`/`%29` — so the Markdown link parser does not break on the closing paren.)

- [ ] **Step 2: Syntax-check the page**

Run: `python3 -c "import ast; ast.parse(open('pages/7_Live_map.py').read()); print('ok')"`
Expected: `ok`.

- [ ] **Step 3: Commit**

```bash
git add pages/7_Live_map.py
git commit -m "docs(ui): cite the staleness, turnover and validation methods with links"
```

---

## Task 4: Verify end-to-end and document

**Files:**
- Modify: `velib-explorer/README.md`
- Modify: `docs/broken-bike-detector-build-log.md`

- [ ] **Step 1: Run the whole suite**

Run: `python3 -m pytest -q -k "not raw_inputs"`
Expected: PASS. (The `test_raw_inputs_that_must_already_exist` failure is pre-existing — it needs gitignored data files absent on this machine. Drop the `-k` filter only if those files are present.)

- [ ] **Step 2: Smoke the running app and sanity-check the pipeline**

The app is already running on port 8501 and the page file is on disk, so Streamlit serves it. Run:
```bash
curl -s -o /dev/null -w "Live_map %{http_code}\n" http://localhost:8501/Live_map
python3 -c "
from velib import config, detect, ui
f=config.LIVE_FOCUS; FOCUS=(f.min_lat,f.max_lat,f.min_lon,f.max_lon)
s,e,r=ui._load_focus_data('paris',FOCUS)
cf=detect.certainty_frame(s,e,r,weight_gap=0.5)
flag=(~cf['flags'].fillna('').str.contains('not_renting'))&(cf['likelihood']>=0.75)&(cf['persistence']>=3)
fd=cf[flag]
print('flagged:', len(fd), '| expected broken:', round((fd['likelihood']*fd['broken_estimate']).sum(),1))
print('persistence range:', int(cf['persistence'].min()), '-', int(cf['persistence'].max()))
"
```
Expected: `Live_map 200`; a small flagged count (fewer than the ~43 renting stations) and a persistence range reflecting the collected history. Record both in the report. (Visual confirmation of the map is the human's — state that.)

- [ ] **Step 3: Document the decision-tool behaviour in the README**

In `velib-explorer/README.md`, in the `### Live map (Les Halles proof of concept)` subsection, append:
```markdown

The live map is a **dispatch tool**, not a browser: a station is **flagged** only
when it is renting, its likelihood clears the sidebar **confidence** bar (default
0.75), and its dock gap has **persisted** for at least K consecutive polls
(default 3 ≈ 3 min, so rebalancing vans and one-poll blips don't trigger it).
The headline is **expected broken units** `Σ L·max(g,0)` over the flagged set,
which discounts each station by its own confidence rather than summing raw gaps.
Unflagged stations are dimmed to context. The methodology panel cites the
staleness (Kaspi–Raviv–Tzur 2016; Poisson/exponential), turnover (empirical-Bayes
shrinkage) and validation (precision@k) methods with links.
```

- [ ] **Step 4: Record the ruling in the build log**

Append to `docs/broken-bike-detector-build-log.md`:
```markdown
## 2026-10-01 — live map as a decision tool

Reworked the live map from a browse-everything gradient into a dispatch tool.
A station is flagged only when renting, above a sidebar **confidence** bar
(`likelihood ≥ τ`, default 0.75), and **persistent** — a new
`detect.gap_persistence` counts consecutive recent polls carrying a dock gap, and
`certainty_frame` now exposes it as `persistence`; flagging requires `≥ K` polls
(default 3) so rebalancing vans and one-poll mis-reports don't trigger. The
headline is **expected broken units** `Σ L·max(g,0)` over the flagged set, which
discounts each station by its own confidence instead of summing raw gaps.
Unflagged renting stations are dimmed to context; out-of-service stay grey. The
methodology panel now cites staleness (Kaspi–Raviv–Tzur 2016, Omega 65:10–16;
Poisson/exponential), turnover (empirical-Bayes shrinkage) and validation
(precision@k) with Wikipedia/DOI links. τ remains a tuning knob, not a
probability — L is still uncalibrated and unvalidated on Paris.
```

- [ ] **Step 5: Commit**

```bash
git add README.md ../docs/broken-bike-detector-build-log.md
git commit -m "docs: live-map decision-tool behaviour and the ruling"
```

---

## Self-Review notes

- **Spec coverage:** "only show unrentable at high certainty" → confidence threshold τ (Task 2) + expected-broken headline discounting (Task 2); "make the algorithm better" → persistence filter (Task 1 + Task 2); "usable/clear decision tool" → flagged-only hot styling, decision-framed metrics, legend, tooltip (Task 2); "cite the equations + Wikipedia links" → Task 3.
- **Type consistency:** `detect.gap_persistence(snapshots)` → Series keyed by `station_id` (Task 1) is consumed only inside `certainty_frame`; the page reads the resulting `persistence` column (Tasks 2–3). `CERTAINTY_COLUMNS` gains `"persistence"` once (Task 1) and the empty-frame test tracks it automatically. Page variables `confidence`, `min_persist`, `flagged`, `flagged_df`, `cf["is_flagged"]`, `expected_broken` are all defined in Task 2 before use; Task 3 touches only the methodology panel.
- **No placeholders:** every code and doc block is complete and exact, with real old/new anchors.
- **Honesty invariant preserved:** `certainty_frame` still builds only on `rank_stations` (persistence is computed from snapshots' public gap, never the disabled labels); `test_ranking_never_reads_the_disabled_labels` is re-run in Task 1 Step 6. τ/persistence are described as tuning knobs, and the "not a calibrated probability / unvalidated on Paris" caveat is kept in Task 3.
- **Pre-existing failure** (`test_raw_inputs_that_must_already_exist`) called out in Task 4 Step 1.
```
