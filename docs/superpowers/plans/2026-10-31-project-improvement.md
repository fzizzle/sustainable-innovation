# Project Improvement Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Get the test suite green, replace the 1.2-hour detector validation with a rolling backtest on the 4 days of collected Lyon data, bring the built data and docs up to date, then act on what the backtest shows.

**Architecture:** One new module, `velib/backtest.py`, replays the detector at past cut-offs by calling the existing `validate.evaluate`. Everything else is a small fix to existing files.

**Tech Stack:** Python 3.14, pandas, pytest, Streamlit.

**Spec:** None. This plan comes from the repo review of 2026-10-31; `docs/validation-log.md` holds the thresholds and earlier results.

## Global Constraints

- Run commands from `velib-explorer/`.
- `velib/validate.py` remains the only module that reads `disabled_bikes` / `disabled_docks`. The backtest goes through `validate.evaluate`.
- No look-ahead: at a cut-off, snapshots, events and rates use only data at or before it.
- Do not retune a parameter on the data that reports it. Log any parameter change and why it was made.
- Report lift over random beside every precision figure.
- Keep `docs/validation-log.md` append-only; superseded entries stay.

## To-do list

**Do now (no decision needed)**
- [x] Task 1: Fix collector detection on macOS
- [x] Task 2: Remove the test that requires optional raw files
- [x] Task 3: Add the rolling backtest and log the results
- [x] Task 4: Rebuild `live` through 4 Oct and correct the README

**Decided by Fred (2026-11-03)**
- [x] Task 5: Make the dock gap the default signal (approved)
- [x] Task 6: Option B: no Kaggle data; the app uses the captured data only
- [x] Task 7: Dropped: the 1–4 Oct data is enough
- [x] Task 8: Done 2026-11-03: the round is ordered by absolute gap, and not-renting stations are listed apart (chosen on 1–2 Oct, confirmed on 3–4 Oct)

## Preliminary result behind this order

A read-only prototype of Task 3 ran on Lyon at 12 cut-offs, 6 h apart, 2–4 Oct (k=20). Mean precision@20:

| Method | alpha=5.0 | alpha=0.5 |
|---|---|---|
| gap only | 0.917 | 0.921 |
| combined (w=0.5) | 0.746 | 0.750 |
| staleness only | 0.225 | 0.279 |
| random | 0.42 | 0.42 |

Staleness stayed below random with a much weaker prior, so the earlier "the prior swamps it" explanation looks insufficient. Cut-offs are not independent, because a broken bike can persist across several, so do not treat them as 12 separate trials. The random baseline swings between 0.27 and 0.80, so read lift per cut-off as well as the mean.

---

### Task 1: Fix collector detection on macOS

`_is_collector` falls back to a liveness check where there is no `/proc`, so `stop()` could kill an unrelated process that reused the PID.

**Files:**
- Modify: `velib-explorer/velib/poller.py:167-177`
- Test: `velib-explorer/tests/test_poller.py` (existing `test_a_recycled_pid_is_not_mistaken_for_the_collector`)

**Interfaces:**
- Produces: `poller._command_line(pid) -> str | None`

- [ ] **Step 1: Confirm the test fails**

Run: `python3 -m pytest tests/test_poller.py -q`
Expected: FAIL on `test_a_recycled_pid_is_not_mistaken_for_the_collector`

- [ ] **Step 2: Replace `_is_collector`**

```python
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
```

- [ ] **Step 3: Run the tests**

Run: `python3 -m pytest tests/test_poller.py -q`
Expected: all pass. `DUMMY` carries the marker on its command line, so the start and stop tests still recognise it.

- [ ] **Step 4: Commit**

```bash
git add velib/poller.py
git commit -m "fix(poller): check the command line on macOS, not just the pid"
```

### Task 2: Remove the test that requires optional raw files

`build.build_all` skips a source whose raw file is missing by design, and `tests/test_build.py:203-208` covers that. The test below asserts the opposite and fails on any fresh clone.

**Files:**
- Modify: `velib-explorer/tests/test_config.py:14-16`

- [ ] **Step 1: Delete `test_raw_inputs_that_must_already_exist`**

Remove:

```python
def test_raw_inputs_that_must_already_exist():
    assert config.KAGGLE_PARQUET.is_file()
    assert config.LIVE_CSV.is_file()
```

- [ ] **Step 2: Run the full suite**

Run: `python3 -m pytest -q`
Expected: 322 passed, 0 failed

- [ ] **Step 3: Commit**

```bash
git add tests/test_config.py
git commit -m "test: stop requiring the optional raw files"
```

### Task 3: Add the rolling backtest and log the results

**Files:**
- Create: `velib-explorer/velib/backtest.py`
- Create: `velib-explorer/tests/test_backtest.py`
- Modify: `docs/validation-log.md` (append)

**Interfaces:**
- Consumes: `validate.evaluate(snapshots, events, rates, k=20, **kwargs)`, `demand.estimate_rates(events, alpha=...)`, `demand.rate_lookup(rates)`, `rentals.infer_events(snapshots)`, `poller.load_snapshots(city)`
- Produces: `backtest.rolling_backtest(snapshots, events, start, end, freq="6h", alpha=demand.DEFAULT_ALPHA, k=20, **kwargs) -> DataFrame` with columns `cutoff, combined, gap only, staleness only, random`

- [ ] **Step 1: Write the failing tests** in `tests/test_backtest.py`

```python
from datetime import datetime, timedelta, timezone

import pandas as pd

from velib import backtest, feeds, rentals

T0 = datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc)


def snap(offset_min, station, docks, disabled):
    ts = pd.Timestamp(T0 + timedelta(minutes=offset_min))
    return {
        "ts": ts, "city": "lyon", "station_id": station,
        "station_name": f"S{station}", "lat": 45.7, "lon": 4.8,
        "capacity": 20, "mechanical": 7, "ebike": 0, "bikes": 7,
        "docks_free": docks, "disabled_bikes": disabled, "disabled_docks": 0,
        "is_installed": True, "is_renting": True, "is_returning": True,
        "last_reported": ts,
    }


def build():
    """`broken` is faulty throughout; `late` only from minute 40."""
    rows = []
    for m in range(0, 61, 10):
        rows.append(snap(m, "broken", docks=10, disabled=3))
        rows.append(snap(m, "late", docks=13, disabled=3 if m >= 40 else 0))
    snaps = pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))
    return snaps, rentals.infer_events(snaps)


def run(snaps, events, k=1):
    return backtest.rolling_backtest(
        snaps, events, start=pd.Timestamp(T0 + timedelta(minutes=30)),
        end=pd.Timestamp(T0 + timedelta(minutes=60)), freq="30min", k=k)


def test_one_row_per_cutoff_with_every_method():
    snaps, events = build()
    out = run(snaps, events)
    assert len(out) == 2
    assert list(out.columns) == list(backtest.COLUMNS)


def test_a_cutoff_cannot_see_labels_from_after_it():
    snaps, events = build()
    assert run(snaps, events)["random"].tolist() == [0.5, 1.0]


def test_the_gap_finds_the_faulty_station():
    snaps, events = build()
    assert run(snaps, events)["gap only"].iloc[0] == 1.0


def test_cutoffs_before_any_data_are_skipped():
    snaps, events = build()
    out = backtest.rolling_backtest(
        snaps, events, start=pd.Timestamp(T0 - timedelta(hours=2)),
        end=pd.Timestamp(T0 - timedelta(hours=1)), freq="30min", k=1)
    assert out.empty
    assert list(out.columns) == list(backtest.COLUMNS)
```

- [ ] **Step 2: Run them to verify they fail**

Run: `python3 -m pytest tests/test_backtest.py -q`
Expected: FAIL with `cannot import name 'backtest'`

- [ ] **Step 3: Write `velib/backtest.py`**

```python
"""
Replay the detector at past moments, using only what was known at each one.

One reading of validate.evaluate is a single moment, and it moves by tenths
between runs. This scores a series of cut-offs instead. Successive cut-offs are
not independent trials: a broken bike can stay broken across several.

    python3 -m velib.backtest
    python3 -m velib.backtest --alpha 0.5 --freq 3h
"""

import argparse

import pandas as pd

from velib import demand, poller, rentals, validate

COLUMNS = ("cutoff", "combined", "gap only", "staleness only", "random")
# Enough history before the first cut-off for rates to mean something.
WARMUP = pd.Timedelta(hours=12)


def rolling_backtest(snapshots, events, start, end, freq="6h",
                     alpha=demand.DEFAULT_ALPHA, k=20, **kwargs):
    """One row per cut-off: each method's precision@k as of that moment."""
    rows = []
    for cutoff in pd.date_range(start, end, freq=freq):
        seen = snapshots[snapshots["ts"] <= cutoff]
        if seen.empty:
            continue
        past = events[events["t_end"] <= cutoff]
        rates = demand.rate_lookup(demand.estimate_rates(past, alpha=alpha))
        table = validate.evaluate(seen, past, rates, k=k, **kwargs)
        scores = table.set_index("method")["precision_at_k"]
        rows.append({"cutoff": cutoff, **scores.to_dict()})
    return pd.DataFrame(rows, columns=list(COLUMNS))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--alpha", type=float, default=demand.DEFAULT_ALPHA)
    parser.add_argument("--freq", default="6h")
    parser.add_argument("-k", type=int, default=20)
    args = parser.parse_args()

    snapshots = poller.load_snapshots("lyon")
    events = rentals.infer_events(snapshots)
    out = rolling_backtest(snapshots, events, snapshots["ts"].min() + WARMUP,
                           snapshots["ts"].max(), args.freq, args.alpha, args.k)
    print(out.round(3).to_string(index=False))
    methods = list(COLUMNS[1:])
    print("\nmean precision@k\n", out[methods].mean().round(3).to_string())
    lift = out[methods].div(out["random"], axis=0)
    print("\nmean lift per cut-off\n", lift.mean().round(3).to_string())


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run the tests**

Run: `python3 -m pytest tests/test_backtest.py -q`
Expected: 4 passed

- [ ] **Step 5: Run it on the real data**

Run: `python3 -m velib.backtest` and `python3 -m velib.backtest --alpha 0.5`
Expected: at alpha=5.0 a dry run gave gap only 0.917, combined 0.692, staleness only 0.192, random 0.409, with mean lift per cut-off of 2.37 / 1.74 / 0.45. These differ a little from the preliminary table because the cut-offs start 12 h after the first poll rather than at midnight. Each run takes under a minute.

- [ ] **Step 6: Append the results to `docs/validation-log.md`**

Add a dated section after the Verdict with the real output of both runs. State: data span and polls; that the prior 1.2-hour readings are superseded as the headline; mean lift per cut-off; which thresholds from the Verdict are met (the blend must beat both single signals); that alpha=0.5 was tried to test the prior explanation, not to tune; and that cut-offs are correlated.

- [ ] **Step 7: Commit**

```bash
git add velib/backtest.py tests/test_backtest.py ../docs/validation-log.md
git commit -m "feat(validate): rolling backtest over the collected Lyon days"
```

### Task 4: Rebuild `live` through 4 Oct and correct the README

**Files:**
- Modify: `velib-explorer/data/live.parquet`, `velib-explorer/data/agg_*_live.parquet` (generated)
- Modify: `velib-explorer/README.md:69`

- [ ] **Step 1: Rebuild**

Run: `python3 -m velib.build --source live`

- [ ] **Step 2: Check the span**

Run: `python3 -c "import pandas as pd; l=pd.read_parquet('data/live.parquet'); print(l.ts.min(), l.ts.max(), l.ts.nunique())"`
Expected: 2026-10-01 10:00 to 2026-10-04 19:10, about 4,800 timestamps

- [ ] **Step 3: Fix the README row**

Replace line 69 with:

```markdown
| `live` | 2026-10-01 → 2026-10-04 | 1 min | Short. Only source with a free-dock count. |
```

- [ ] **Step 4: Check the record pages**

Run: `python3 -m pytest -q`, then `streamlit run app.py` and open Overview, Time patterns and Stations with the live dataset selected.
Expected: tests pass; pages load and show data through 4 Oct.

- [ ] **Step 5: Commit**

```bash
git add data/live.parquet data/agg_*_live.parquet README.md
git commit -m "data: rebuild the live dataset through 4 Oct 2026"
```

### Task 5: Make the dock gap the default signal (decision needed)

Do this only if Task 3 confirms the preliminary result and Fred agrees. It changes which stations the app flags, and it concedes the two-signal pitch in the product.

**Files:**
- Modify: `velib-explorer/views/6_Broken_bikes.py:32`
- Modify: `velib-explorer/views/7_Live_map.py:45`
- Modify: `velib-explorer/README.md:288-294`

- [ ] **Step 1: Set the slider default to 1.0 in both views**

Change the default from `0.5` to `1.0`; leave the slider so staleness can still be explored:

```python
"Weight on the dock gap (vs Kaspi staleness)", 0.0, 1.0, 1.0, 0.05
```

Keep `detect.DEFAULT_WEIGHT_GAP` at 0.5, because it is what the logged `combined` rows measure.

- [ ] **Step 2: Check the confidence bar**

Likelihood now equals `gap_score`, so the 0.75 bar means something different. Run the app, open Live map, and compare the flagged count at 1.0 and 0.5 on the same poll. If flags jump or vanish, note it for Fred before changing the bar.

- [ ] **Step 3: Update the README paragraph**

Rewrite "On the data collected so far, the dock gap does the work" using the Task 3 figures, and say the default is now the gap alone.

- [ ] **Step 4: Commit**

```bash
git add views/6_Broken_bikes.py views/7_Live_map.py README.md
git commit -m "feat(ui): default the detector to the dock gap"
```

### Task 6: Get the Kaggle file, or retire `kaggle2025` (decision needed)

Option A (needed for a full Era comparison): Fred downloads `velib_concat.parquet` from `kaggle.com/datasets/adrienmorel97/velib-data` and saves it as `velib-data/kaggle_velib_dec2025.parquet`. Then run `python3 -m velib.build --source kaggle2025`, check the Era comparison page, and commit `data/kaggle2025.parquet` and `data/agg_*_kaggle2025.parquet`.

Option B: leave the code as it is and state in the README that the hosted app has no December 2025 data.

### Task 7: Restart collection (decision needed)

There is no data after 4 Oct. `./run_poller.sh start` resumes it, but only while this Mac is on and until the next reboot. Fred decides whether more data is needed: a weekday and weekend mix and at least one further week would test whether Task 3's result holds. If so, plan a launchd job or an always-on host separately.

### Task 8: Settle the open questions in the build log (decision needed)

Both come from the final branch review in `docs/broken-bike-detector-build-log.md`: (a) separate `not_renting` stations; (b) order by absolute gap, drop `suspect_bikes`, or raise `GAP_SATURATION`. Evaluate (b) with `velib.backtest` on data not used to pick it, once Task 7 has supplied some. Do not choose it on the same 4 days.
