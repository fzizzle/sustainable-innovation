# Bounce-Back Signal Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Infer "bounce-backs" from the station feed (a bike rented and the same type docked again at that station within a few minutes), score each station by how far its bounce-backs exceed coincidence, and test on the Lyon backtest whether that finds disabled bikes the dock-gap round misses. Ship it in the app only if the test passes.

**Architecture:** A new label-blind module `velib/bounce.py` turns snapshots into typed events, pairs a rental with a same-type return and scores each station against a calibrated coincidence null. `velib/backtest.py` gains one scorer that compares the bounce ranking with random on the stations the dispatched round leaves out. `velib/validate.py` gains one label helper for the leading-indicator check. The experiment is chosen on 1–2 Oct and confirmed once on 3–4 Oct, and the result is logged either way. UI work (Task 5) happens only after a pass.

**Tech Stack:** Python 3.14, pandas 3, pytest. No new dependencies (the Poisson tail is computed with `math`).

**Spec:** None separate. This plan is the spec, and it follows the conversation of 2026-11-23 and the probe in "Why this is an experiment first" below. Read `velib/rentals.py` (interval rules) and `velib/backtest.py` (`score_dispatch`) before starting.

## Why this is an experiment first

A frequency-only probe on Lyon (1–4 Oct, 465 stations, 60 s polls; no labels read) found:

| Window W | Rental → same-type return, nothing else in between | Coincidence expected from return rates alone | Return → same-type rental (mirror) |
|---|---|---|---|
| 2 min | 6,087 | ≈7,694 | 9,491 |
| 3 min | 9,685 | ≈11,300 | 13,766 |
| 5 min | 13,849 | ≈18,064 | 18,364 |

Network-wide there is **no excess** over coincidence. Lyon averages about 3 returns an hour per station, so a "return within 2 minutes" happens by chance about 6% of the time. A rent and a return inside the same poll cancel to zero and are invisible, and those are probably the quickest true bounces. Any signal can only be a per-station excess, and it may not exist. So the plan builds the cheapest test that can kill the idea, with the kill rule written down before the test runs.

A second limit: Lyon's label (`num_vehicles_disabled`) counts bikes the operator already knows are broken. That is the same population the gap catches. Bounce-back is meant to catch broken bikes the feed still counts as available, and Lyon cannot label those. The backtest can therefore only check two proxies, both below:
1. **Off-round precision:** among stations the dispatched round does *not* visit, does the bounce top-k hold a disabled bike more often than random?
2. **Leading indicator:** does a bounce excess at a cut-off predict that the station's `disabled_bikes` rises within the next 6 hours (a rider reports it, the operator disables it)?

Only the blind Paris field walk (plan A3) can test the blind spot directly.

## Prior work

- **Kaspi, Raviv & Tzur (2016), *Omega* 65:10–16, doi:10.1016/j.omega.2015.12.003, Section 5.3** proposes this signal: a round trip of under 2 minutes with the same start and end station "may indicate that the bicycle is unusable". They offer it only as a way to raise their Bayesian prior, and never test it. This plan's 2-minute default comes from there. No one appears to have tested it on station counts alone.
- **Citi Bike's open trip data** drops trips under 60 s as "false starts or users trying to re-dock a bike". A 60 s poll hides most of those anyway, so the bounces this plan can see (1 to 5 minutes) are the cleaner part of the signal.
- **Why the Kaspi staleness score failed here.** The core method needs bike identities: each rental that skips a bike is evidence against that bike. We only have the paper's Section 5.2 add-on (idle time at a non-empty station), which fires only when a whole station stops renting. It is not a per-bike score. Do not reuse it as the null here. Task 2's null is built separately.

## Global Constraints

- Only `velib/validate.py` may read `disabled_bikes` or `disabled_docks`. `velib/bounce.py` must pass a test proving its output is identical with those columns set to `pd.NA` (pattern: `tests/test_detect.py::test_ranking_never_reads_the_disabled_labels`).
- Single city per call: `station_id` is unique only within a city. Raise `ValueError` on a multi-city frame, as `detect.rank_stations` does.
- An interval counts only if it is *clean* under `rentals.infer_events` rules (docks conserved, capacity unchanged, renting at both ends) **and** no longer than `config.MAX_POLL_MINUTES` (5.0). A collection break never bridges a pair.
- A score at cut-off `t` uses only snapshots with `ts <= t`.
- `docs/validation-log.md` is append-only and dated. Log the result whether it passes or fails.
- Run tests with `python3 -m pytest` from `velib-explorer/` (if pandas is not installed system-wide: `uv run --no-project --with-requirements requirements.txt python -m pytest`).
- Branch `feat/bounce-back` off `velib-explorer`, merged by pull request. Commit prefixes as in the log: `feat(detector)`, `feat(backtest)`, `docs(validation)`.

## Review Focus

1. **A collection break between rental and return.** Polls at 10:00, 10:01 (rental), then nothing until 10:09 (return). Expected: no bounce. The 8-minute interval is not clean. Test in Task 1.
2. **A station with no returns in the look-back.** Expected: the coincidence rate comes from the shrinkage prior, never zero. With a zero rate, one chance pair would give p = 0 and put the station at the top. Test in Task 2.
3. **Missing type split (`mechanical` or `ebike` is NA).** Expected: that interval is `other`. It breaks any pair across it and pairs nothing. Test in Task 1.
4. **Rows after the cut-off.** Expected: the score at `t` does not change when later rows are added. Test in Task 3.
5. **A rental and a return of different types** (mechanical out, e-bike in). Expected: not a bounce. Test in Task 1.

---

### Task 1: Typed events and bounce pairs

**Files:**
- Create: `velib-explorer/velib/bounce.py`
- Test: `velib-explorer/tests/test_bounce.py`

**Interfaces:**
- Consumes: `feeds.SNAPSHOT_COLUMNS` frames, `config.MAX_POLL_MINUTES`.
- Produces:
  - `typed_events(snapshots: pd.DataFrame) -> pd.DataFrame` with columns `("station_id", "city", "t_start", "t_end", "event")`. `event` is one of the constants `RENT_MECH = "rent_mechanical"`, `RENT_EBIKE = "rent_ebike"`, `RETURN_MECH = "return_mechanical"`, `RETURN_EBIKE = "return_ebike"`, `QUIET = "quiet"`, `OTHER = "other"`.
  - `bounce_pairs(events: pd.DataFrame, window_min: float) -> pd.DataFrame` with columns `("station_id", "t_rent", "t_return", "bike_type", "minutes")`, one row per bounce. `bike_type` is `"mechanical"` or `"ebike"`.

Event rules, per consecutive snapshot pair of one station. Let Δm and Δe be the changes in `mechanical` and `ebike`:
- not clean (as in `rentals.infer_events`), or interval > `MAX_POLL_MINUTES`, or Δm/Δe NA → `OTHER`
- Δm = −1, Δe = 0 → `RENT_MECH`; Δm = 0, Δe = −1 → `RENT_EBIKE`; Δm = +1, Δe = 0 → `RETURN_MECH`; Δm = 0, Δe = +1 → `RETURN_EBIKE`
- Δm = Δe = 0 → `QUIET`; anything else → `OTHER`

Pairing: a rental at `t_end = t_r` pairs with the first later event at the same station if every event in between is `QUIET`, that event is a return of the same type, and `t_end(return) − t_r <= window_min`. One rental pairs with at most one return.

- [ ] **Step 1: Write the failing tests** in `tests/test_bounce.py`, using a `snap()` helper like `tests/test_backtest.py`'s, extended with `mechanical`/`ebike` arguments:
  - `test_a_rent_then_same_type_return_within_the_window_is_a_bounce`: polls at minutes 0, 1, 2 with mechanical 5→4→5, `bounce_pairs(..., window_min=2)` has 1 row, `minutes == 1.0`, `bike_type == "mechanical"`.
  - `test_a_return_beyond_the_window_is_not_a_bounce`: 5→4 at minute 1, quiet, 4→5 at minute 4, window 2 → 0 rows.
  - `test_any_other_change_in_between_breaks_the_pair`: 5→4, then an e-bike return, then 4→5 → 0 rows.
  - `test_a_different_type_return_is_not_a_bounce` (Review Focus 5).
  - `test_a_collection_break_is_never_bridged` (Review Focus 1): polls at 0, 1, 9, window 10 → 0 rows.
  - `test_missing_type_split_is_other` (Review Focus 3): `ebike = pd.NA` on one poll → that interval's `event == "other"`.
  - `test_a_van_move_is_other`: Δm = −4 → `"other"`.
  - `test_bounce_is_label_blind`: the output of `typed_events` and `bounce_pairs` is identical with `disabled_bikes`/`disabled_docks` set to `pd.NA`.
  - `test_typed_events_refuses_two_cities`: `pytest.raises(ValueError)`.

- [ ] **Step 2: Run and see them fail.** `python3 -m pytest tests/test_bounce.py -v`. Expected: ImportError / FAIL.

- [ ] **Step 3: Implement `typed_events` and `bounce_pairs` in `velib/bounce.py`.** Vectorise `typed_events` with `groupby().shift(1)` as `rentals.infer_events` does. `bounce_pairs` can loop per station over the event list (the probe did 2.3 M rows in under a minute). Module docstring: the label-blind rule, the "same-poll bounces are invisible" limit, and the probe numbers.

- [ ] **Step 4: Run and see them pass.** Same command. Expected: all PASS. Then run the full suite: `python3 -m pytest`, which should still pass with no edits to other tests.

- [ ] **Step 5: Commit** `feat(detector): infer bounce-backs from typed station events`.

### Task 2: Station score against a calibrated coincidence null

**Files:**
- Modify: `velib-explorer/velib/bounce.py`
- Test: `velib-explorer/tests/test_bounce.py`

**Interfaces:**
- Consumes: Task 1's `typed_events`, `bounce_pairs`.
- Produces: `bounce_scores(snapshots: pd.DataFrame, as_of: pd.Timestamp, lookback: pd.Timedelta = DEFAULT_LOOKBACK, window_min: float = DEFAULT_WINDOW_MIN, alpha_hours: float = DEFAULT_ALPHA_HOURS) -> pd.DataFrame`, indexed by `station_id`, with columns `("rentals", "bounces", "expected", "excess", "p_value")`, sorted by `p_value` ascending, then `excess` descending, then `station_id` ascending. Constants: `DEFAULT_WINDOW_MIN = 2.0`, `DEFAULT_LOOKBACK = pd.Timedelta(hours=24)`, `DEFAULT_ALPHA_HOURS = 5.0` (the same prior weight as `demand.DEFAULT_ALPHA`). Task 4 may change the first two defaults.

The null. This is the part the tests do not pin down, so here it is in full. Use only events with `t_end` in `(as_of − lookback, as_of]`:
1. For each station s and type X: `return_rate[s, X]` = (clean type-X returns + `alpha_hours` × network type-X rate) / (clean exposure hours + `alpha_hours`), in returns per minute. Exposure is the summed minutes of non-`OTHER` intervals. This is Gamma–Poisson shrinkage, as in `demand.estimate_rates`.
2. `raw_expected[s]` = Σ over s's rentals of type X of `1 − exp(−return_rate[s, X] × window_min)`.
3. Calibration: `c = network bounces / network raw_expected` over the same look-back (c = 1 when the denominator is 0). Then `expected[s] = c × raw_expected[s]`. The probe shows the raw null over-predicts, because it ignores the "nothing in between" rule. Calibrating makes the network excess zero by construction, so a station only stands out against other stations.
4. `excess = bounces − expected`, and `p_value = P(Poisson(expected) >= bounces)`, computed with `math` (1.0 when `bounces == 0`).

- [ ] **Step 1: Write the failing tests:**
  - `test_a_station_with_repeated_bounces_outranks_a_busy_clean_one`: station "bad" has 4 bounces out of 6 rentals; station "busy" has 30 rentals, returns at 3 per hour and 1 bounce. `bounce_scores(...).index[0] == "bad"`.
  - `test_no_returns_in_the_lookback_uses_the_prior_not_zero` (Review Focus 2): a station with 1 rental, 1 bounce and no other returns has `expected > 0` and `p_value < 1` but `> 0.01`.
  - `test_network_excess_is_zero_after_calibration`: `abs(scores["excess"].sum()) < 1e-9` on a mixed frame.
  - `test_events_outside_the_lookback_are_ignored`: a bounce 25 h before `as_of` with the default look-back → `bounces == 0`.
  - `test_scores_are_label_blind`.
- [ ] **Step 2: Run and see them fail.** `python3 -m pytest tests/test_bounce.py -v`
- [ ] **Step 3: Implement `bounce_scores`** with the null above. Write a private `_poisson_sf(k: int, mu: float) -> float` as `1 − Σ_{i<k} e^{−mu} mu^i / i!`.
- [ ] **Step 4: Run and see them pass**, then run the full suite.
- [ ] **Step 5: Commit** `feat(detector): score stations by bounce-backs over coincidence`.

### Task 3: Backtest scorer and label helper

**Files:**
- Modify: `velib-explorer/velib/validate.py`, `velib-explorer/velib/backtest.py`
- Test: `velib-explorer/tests/test_validate.py`, `velib-explorer/tests/test_backtest.py`

**Interfaces:**
- Consumes: `bounce.bounce_scores`; the existing `detect.certainty_frame`, `detect.dispatch_round`, `detect.round_candidates`, `validate.label_stations`, `validate.precision_at_k`, `validate.baseline_random`, `backtest._cutoff_data`.
- Produces:
  - `validate.disabled_rises(snapshots: pd.DataFrame, cutoff: pd.Timestamp, horizon: pd.Timedelta) -> pd.DataFrame` with columns `("station_id", "rises")`. `rises` is True when the station's maximum `disabled_bikes` in `(cutoff, cutoff + horizon]` is above its last value at or before `cutoff`. Stations with an NA at either end are left out (unknown is not "no").
  - `backtest.score_bounce(snapshots, events, cutoffs, k=20, window_min=bounce.DEFAULT_WINDOW_MIN, lookback=bounce.DEFAULT_LOOKBACK, horizon=pd.Timedelta(hours=6)) -> pd.DataFrame` with `BOUNCE_COLUMNS = ("cutoff", "off_round", "hits", "random", "rise_hits", "rise_random")`, one row per cut-off:
    - `off_round` is the number of stations in the bounce top-k, chosen from `round_candidates(frame)` that are **not** in `dispatch_round(frame, min_persist=detect.DEFAULT_MIN_PERSIST, min_docks=detect.DEFAULT_MIN_DOCKS)` and have `bounces >= 1`. Build `frame` as `score_dispatch` does.
    - `hits`: how many of those stations hold a disabled bike at the cut-off (`label_stations`). `random`: `baseline_random` over the labelled off-round candidates.
    - `rise_hits`: how many of them have `rises` True. `rise_random`: the share of off-round candidates with `rises` True.

- [ ] **Step 1: Write the failing tests:**
  - `test_validate.py::test_disabled_rises_sees_only_the_horizon`: disabled 0 at the cut-off, 2 at +3 h, horizon 6 h → True; the same with a 2 h horizon → False.
  - `test_validate.py::test_disabled_rises_skips_unknown_stations`: an NA at the cut-off → the station is absent.
  - `test_backtest.py::test_bounce_scorer_excludes_stations_on_the_round`: a station that is both flagged (gap ≥ 5 for 3 polls) and bouncing is not counted in `off_round`.
  - `test_backtest.py::test_bounce_scorer_cannot_see_after_its_cutoff` (Review Focus 4): adding bounces after the cut-off leaves `off_round` and `hits` unchanged.
- [ ] **Step 2: Run and see them fail.** `python3 -m pytest tests/test_validate.py tests/test_backtest.py -v`
- [ ] **Step 3: Implement both functions.** `score_bounce` passes the full `snapshots` to `validate.disabled_rises` only. Everything else gets `seen` from `_cutoff_data`. Add a CLI flag to `backtest.main`: `--bounce`, plus `--window` (float) and `--lookback` (e.g. `24h`), `--from` and `--to` (ISO dates bounding the cut-offs). It prints the table and the pooled lines `pooled hits / off_round` against the mean `random`, and the same for rises. Cut-offs: `pd.date_range(max(from, data start + WARMUP), to, freq="3h")`. A cut-off whose `cutoff + horizon` falls past the last snapshot gets `rise_hits`/`rise_random` as NA and is left out of the pooled rise line. A truncated horizon would read as "no rise".
- [ ] **Step 4: Run and see them pass**, then run the full suite.
- [ ] **Step 5: Commit** `feat(backtest): score bounce-backs off the dispatched round`.

### Task 4: Choose on 1–2 Oct, confirm once on 3–4 Oct, log it

**Files:**
- Modify: `docs/validation-log.md` (append), `velib-explorer/velib/bounce.py` (defaults, only if chosen values differ)

**Interfaces:**
- Consumes: Task 3's CLI.
- Produces: a dated log entry and a recorded **GO** or **NO-GO**.

The kill rule. Write it into the log entry *before* running Step 2:
- **Choose** on cut-offs in 1 Oct 22:00 → 2 Oct 23:59 UTC (warm-up excluded), over the grid W ∈ {2, 3, 5} min × look-back ∈ {6 h, 24 h}. Pick the configuration with the highest pooled off-round lift (pooled hits / pooled off_round ÷ mean random). On a tie, take the smaller W, then the shorter look-back.
- **Confirm** that one configuration once, on cut-offs in 3 Oct 00:00 → 4 Oct 19:10 UTC.
- **GO** only if on the confirm half: (a) the pooled off-round lift is ≥ 1.25, **and** (b) precision beats random at ≥ 2/3 of the cut-offs, **or** the pooled rise lift (rise_hits / off_round ÷ mean rise_random) is ≥ 1.5. Otherwise **NO-GO**.

- [ ] **Step 1: Append the pre-registration** (the grid, the halves, the GO rule above) as a dated entry headed `## 2026-11-23: bounce-back signal, pre-registered`, and commit it **before** any labelled run: `docs(validation): pre-register the bounce-back test`.
- [ ] **Step 2: Run the six choose-half configurations**, e.g. `python3 -m velib.backtest --bounce --window 2 --lookback 24h --from 2026-10-01 --to 2026-10-02T23:59`. Record all six pooled lifts in the entry.
- [ ] **Step 3: Run the chosen configuration once on the confirm half**, and record the table, both pooled lifts and the verdict. Do not re-run with other settings after seeing this.
- [ ] **Step 4: If GO and the chosen W or look-back differ from the defaults**, update `DEFAULT_WINDOW_MIN`/`DEFAULT_LOOKBACK` in `bounce.py` and run the suite.
- [ ] **Step 5: Commit** `docs(validation): bounce-back signal, <GO|NO-GO> on 3–4 Oct`. On NO-GO, also add one bullet to the README's **Honest limits** ("Bounce-backs did not help: at 60-second polls…") with the numbers, then stop. Task 5 does not run.

### Task 5 (only on GO): Show it as context, not as a dispatch rule

Do not write this task out until Task 4 says GO. Its shape depends on the numbers. The intended scope:
- On the station panel, a fourth card in the "why" row: "Bounce-backs, last 24 h: *n* (≈*e* expected by chance)", using `bounce_scores`. It appears only when `bounces >= 1`.
- In the sidebar, a short **watch list**: the off-round bounce top-k, labelled as unconfirmed, with the rule in plain words, like the main rule.
- The dispatch rule (`detect.flagged`) stays unchanged. A held-out check (plan A2) has to pass before bounce-back can put a station on the round.

Plan it with superpowers:writing-plans at that point, against `views/detector.py` and `velib/ui.py`.
