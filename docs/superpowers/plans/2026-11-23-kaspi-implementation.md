# Kaspi Action Plan: Implementation, 2026-11-23

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Spec:** `docs/superpowers/plans/2026-11-23-kaspi-action-plan.md` (items K1–K6). This file is the detailed plan that the action plan asks for before each item.

**Goal:** Carry out K1–K5, and show every detection method this project has tried side by side, with lift over random, on every label that can score it.

**Architecture:** K2 adds per-type rentals to `rentals.infer_events` and two options to `demand.estimate_rates` (a minimum bike count, and a neighbour prior). K3 adds `velib/floor.py`. K4 adds a fair outage label to `velib/validate.py` and a scorer to `velib/backtest.py`. K1 extends `velib/fieldwork.py` with extra blind groups and a blind-spot count. A new `backtest.compare_methods` scores every method on every label and is saved with the report. The validation page gets a "Every method we tried" section.

**Tech stack:** Python 3.13, pandas, pytest, Streamlit, Plotly. Tests: `cd velib-explorer && python -m pytest -q`.

## Global constraints

- `velib/validate.py` stays the only module that reads `disabled_bikes` / `disabled_docks`. New label functions go there. `floor.py` gets a label-blindness test like `test_bounce_is_label_blind`.
- No look-ahead: every scorer uses only data at or before the cut-off, except labels built in `validate`.
- Pre-register the K4 stop rule and the K1 pass rule in `docs/validation-log.md` before running anything labelled.
- 1–4 Oct has been used three times. Results on it for new signals (K2 rates, K3 floor, K4 outage) are *exploratory*, and say so wherever shown. Confirmation waits for A1 days.
- Lift over random beside every precision figure.
- Defaults of the shipped detector (gap-only round) do not change.

## Task 1: K5, cite the paper

**Files:** `README.md` (root, method section), `velib-explorer/README.md`.

- [ ] Add a "Prior work" paragraph naming Kaspi, Raviv & Tzur (2016), *Omega* 65, 10–16, doi:10.1016/j.omega.2015.12.003. Staleness is its §5.2 add-on; the core method needs bike and dock IDs the open feed lacks; bounce-backs are §5.3 and did not pass (link the validation-log entry). One line on what is new: the paper was tested only in simulation; this project scores against a real published label (Lyon) and a blind field walk (Paris).
- [ ] Commit `docs(readme): cite Kaspi, Raviv & Tzur and say what the project adds`.

## Task 2: K2, demand that a station's own bikes cannot suppress

**Files:** `velib/rentals.py`, `velib/demand.py`, `tests/test_rentals.py`, `tests/test_demand.py`.

Interfaces produced:
- `rentals.EVENT_COLUMNS` gains `rentals_mechanical`, `rentals_ebike` (Int32): the fall in each type's count on a clean interval, else 0.
- `demand.estimate_rates(events, alpha=5.0, min_bikes=1, bike_type=None, stations=None, radius_m=400.0)`. `bike_type` in {None, "mechanical", "ebike"}: None counts all rentals with exposure where `bikes_start >= min_bikes`; a type counts `rentals_<type>` with exposure where `<type>_start >= min_bikes`. `stations`: a frame with `station_id, lat, lon`; when given, each station-hour shrinks toward the exposure-weighted rate of other stations within `radius_m` in the same hour (falling back to the network mean when none has exposure). Output columns unchanged.
- `demand.kaspi_rates(events, snapshots, bike_type=None)`: the K2 setting, `min_bikes=3` with the neighbour prior, returned via `rate_lookup`.

Steps:
- [ ] Test: `infer_events` on a poll pair where mechanical falls 1 and e-bikes stay gives `rentals_mechanical == 1`, `rentals_ebike == 0`; on an ambiguous pair both are 0. Run, watch fail, implement, pass.
- [ ] Test (the plan's test): a synthetic station rented at 6/h while it holds ≥ 3 bikes, then sitting at 2 bikes that are never rented for as long again. `min_bikes=1, alpha=0` gives a rate below 6; `min_bikes=3, alpha=0` gives 6. Fail, implement, pass.
- [ ] Test: `bike_type="ebike"` counts only e-bike rentals over e-bike exposure.
- [ ] Test: neighbour prior. Station A has no exposure in hour 8 under the threshold beyond a sliver; B (within 400 m) has rate 10, C (5 km away) rate 0; A's shrunk rate is pulled toward 10, not toward the network mean.
- [ ] Full suite green. Commit `feat(demand): rates that a station's own broken bikes cannot hold down (K2)`.

## Task 3: K3, the floor signal

**Files:** create `velib/floor.py`, `tests/test_floor.py`.

Interface produced: `floor.floor_scores(snapshots, events, as_of, rates_by_type, lookback=24h, max_floor=3, prior=0.01)` → DataFrame indexed by `station_id`, columns `floor_mechanical, floor_ebike` (int, 0 when none), `floor_minutes_*`, `expected_renters_*`, `p_unusable_*`, `expected_unusable` (sum over types), sorted by `expected_unusable` descending, ties by `station_id`. `rates_by_type` is `{"mechanical": lookup, "ebike": lookup}` as `demand.rate_lookup` returns.

Definitions, per station and type, over clean events in `(as_of - lookback, as_of]`:
- floor `m`: the lowest start count in 1..`max_floor`, counted only if the station *arrived* at it at least twice (two separate runs of intervals starting at `m`). Else no floor.
- time at floor `t`: minutes of clean intervals starting at `m` with no rental of that type.
- expected renters `mu*t`: sum over those intervals of rate(station, hour, type) × minutes/60, rates resolved through `detect.RateTable`.
- `p_unusable = prior / (prior + (1 - prior) * exp(-mu*t))`, the Bayes posterior that a floor bike is unusable given no rental; `expected_unusable = m × p_unusable`.

Steps:
- [ ] Test: a station that falls to 2 mechanical bikes twice and sits there 3 h at 6/h scores `floor_mechanical == 2` and `p_unusable` near 1; a station that sits at 2 with rate 0.1/h scores near the prior.
- [ ] Test: a station that reaches its minimum only once has no floor.
- [ ] Test: data after `as_of` is ignored.
- [ ] Test: label blindness (scores unchanged when `disabled_*` are blanked).
- [ ] Full suite green. Commit `feat(floor): count-level version of Kaspi's core idea (K3)`.

## Task 4: K4, staleness on a label that can see it

**Files:** `velib/validate.py`, `velib/backtest.py`, tests, `docs/validation-log.md`.

Interfaces produced:
- `validate.goes_out_of_service(snapshots, cutoff, horizon=1h)` → `station_id, goes_out`: among stations renting and not dark at their last poll at or before `cutoff`, whether any poll in `(cutoff, cutoff + horizon]` is not renting or dark. Stations with no poll in the horizon are left out.
- `backtest.score_outage(snapshots, events, cutoffs, k=20, rates="default"|"kaspi")` → `cutoff, picked, hits, random`: top k by `staleness` among renting, non-dark stations; hits that go out of service within the hour; random = the base rate over the same population.

Steps:
- [ ] Tests for both, fail, implement, pass.
- [ ] Pre-register in the validation log before the first labelled run: staleness "predicts outage" if the pooled lift (pooled hits / pooled picked ÷ mean random) is ≥ 1.5 on 1–4 Oct with K2 rates, ahead of random at ≥ 2/3 of cut-offs. Exploratory only, since 1–4 Oct is reused; a pass moves staleness toward the station panel only after A1 days confirm it. A fail drops staleness from the ranking for good (B2).
- [ ] Commit tests + code + pre-registration (`feat(validate): score staleness on stations that stop renting (K4)`).

## Task 5: K1, Kaspi signals on the blind walk

**Files:** `velib/fieldwork.py`, `tests/test_fieldwork.py`, `views/validation.py`.

Interfaces:
- `build_walk(ranked, n_top=10, n_control=10, seed=None, walk="", extra=None, n_extra=None)`. `extra` is `{group_name: ordered frame}`; each takes its top `n_extra` (default `n_top`) stations not already chosen. Controls are drawn after, excluding all chosen stations. The sheet gains per-bike columns `fault_type` (flat tyre, chain, saddle missing, saddle reversed, battery, dock, other) and `shown_available` (did the app count this bike as available). No scores or groups on the sheet.
- `score_walk` keeps its keys and adds `groups` — `{group: {"n", "hit_rate", "lift"}}`, lift against control — and `blind_spot`, the count of rows with a fault and `shown_available` yes.
- The validation page's field check adds a "Staleness" and a "Floor" group (off the round) and shows per-group results.
- [ ] Tests first for each; full suite green.
- [ ] Pre-register the K1 pass rule in the log: "a Kaspi group finds broken available bikes at ≥ 1.5× the control rate".
- [ ] Commit `feat(fieldwork): put Kaspi signals on the blind walk (K1)`.

## Task 6: Every method, side by side

**Files:** `velib/backtest.py`, `tests/test_backtest.py`, `views/validation.py`, `tests/test_validation_page.py`.

Interface: `backtest.compare_methods(snapshots, events, cutoffs, k=20)` → long table `cutoff, method, label, picked, hits, random`. Methods: `gap only`, `combined`, `staleness`, `staleness (K2 rates)`, `floor (K3)`, `bounce-backs`, each picking its top k. Labels: `disabled now` (all renting rankable stations), `disabled off the round` (round candidates not on the dispatched round), `out of service within 1 h`. `random` is the base rate over that label's population. `save_report` writes it as `backtest_methods.parquet`; `summarise_methods(table)` pools it into `method, label, precision, random, lift, ahead, checks`.

- [ ] Tests: on a tiny synthetic frame, every (method, label) pair appears; random equals the label's base rate; summarise pools hits / picked.
- [ ] Validation page: a section "Every method we tried": a lift heatmap (method × label), the pooled table with lift beside precision, and a note marking which rows are exploratory on reused days. Missing table → the page still renders the rest.
- [ ] Commit `feat(validation): compare every method on every label`.

## Task 7: Run and record

- [ ] Log the K2 change in rates on 1–4 Oct (label-free): median and quartiles of default vs K2 rate per station-hour, and how many station-hours rise.
- [ ] Run the K4 test once and log the verdict.
- [ ] `python -m velib.backtest --save`; log the pooled method table in the validation log, and add its headline to the README.
- [ ] Commit `docs(validation): Kaspi signals compared on every label`.

## Not done

K6 (dock-side mirror) is optional in the spec and needs the walk first. Left out.
