# Review Fixes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the detector do what its page says, score the round the app actually dispatches, and make the Paris field walk safe to run before A2 and A3 of the [2026-11-05 improvement plan](2026-11-05-improvement-plan.md).

**Architecture:** `velib/detect.py` becomes the single source of the round. It owns the threshold-aware persistence, the new `dark` outage mark, the flag test and the round ordering. The detector page, the backtest and the field walk all call those helpers, so they cannot drift apart again. The backtest gains a fourth table that scores the dispatched round. The top-20 table stays, as a benchmark.

**Tech Stack:** Python 3, pandas, Streamlit (AppTest for page tests), pydeck, Plotly, pytest.

**Spec:** the 2026-11-22 review by Astra (GPT-6.2), Argon and Neon (Gemini 4), triaged in the session that wrote this plan. The verified findings and the decisions are in **Background** below. That section is the spec.

## Background (the spec)

**Measured on the shipped data, 24 Lyon checks, 3-hourly, 2–4 Oct:**

| Selection | Mean precision per check | Pooled | Flagged per check |
|---|---|---|---|
| Top 20 by dock gap (`rank_stations(weight_gap=1)`, what the README reports) | 91.7% | — | 20 |
| The round as dispatched (≥5 docks, 3 polls, `min_bikes=0`) | 73.9% | 84.2% | 11.9 |
| …of which zero bikes and zero free docks ("dark") | — | **0%** (0 of 27) | 1.1 |
| …of which zero bikes, not dark | — | 86% (36 of 42) | 1.8 |
| The round without dark stations | 85.6% | 93.0% | 10.8 |

On Paris, 0 dark flags appear at the same 24 checks.

**Decisions:**
1. **Dark stations leave the round (option b).** A renting station that reports zero bikes and zero free docks, with capacity > 0, is marked `dark`. It is never flagged. It is listed with the out-of-service stations as an outage for the operator. Zero-bike stations that are not dark stay on the round. *This rule was chosen on 1–4 Oct data, so A2 must confirm it on held-out days.*
2. **Persistence counts polls that meet the threshold.** In the plain rule, a poll counts towards "held for N min" only if it has at least `min_docks` unaccounted docks. A collection break of more than 5 minutes ends the run. Analyst mode keeps the existing ≥1-dock debounce. Making analyst persistence follow the suspicion line is out of scope.
3. **The README headline becomes the dispatched round.** The top-20 figure stays as the benchmark the earlier work was tuned on.
4. **The field walk tests the round.** Its top group is the dispatch order, and it is scored against the uploaded key, not a key rebuilt at upload time.

**Deferred:** do not do these in this plan.
- Caching `certainty_frame` per poll. Revisit after A1, when the data is about 2 weeks long.
- Demand rates keyed by local hour.
- `agg_hourly` UTC bucketing. No page reads that file.
- The DST collision in the replay slider.
- `spread_labels` overlap.
- The pydeck reselect desync.
- The segmented-control deselect.
- Duration columns that sort as text.
- `net_flow` partial hours.
- Dead code and the stale app README. These are items D4 and D5 of the 2026-11-05 plan.

## Global Constraints

- Branch: `fix/review-2026-11-22` from `velib-explorer`. Run every command from `velib-explorer/`.
- Test command, because there is no project venv: `uv run --offline --no-project --with-requirements requirements.txt python -m pytest -q`. The full suite must stay green after every task. 393 tests passed at the start.
- `velib/validate.py` stays the only module that reads `disabled_bikes` / `disabled_docks`.
- No look-ahead. Each backtest cut-off sees only snapshots with `ts <= cutoff` and events with `t_end <= cutoff`.
- Report lift over random beside every precision figure.
- `docs/validation-log.md` is append-only.
- Times shown to people are Paris time (`config.local`). That includes download filenames.
- Copy is plain words, in the existing voice of the page.
- `station_id` is unique only within a city. Any new grouping by `station_id` alone needs a single-city input, which `rank_stations` already enforces.

## Review Focus

1. **The collector stops in the middle of a fault.** Persistence and `held_since` must restart after a break of more than 5 minutes, not bridge it. The test is in Task 1.
2. **A station is both not renting and dark.** It is counted once in the outage list, it is never flagged, and its explanation says "out of service". The test is in Task 3.
3. **A completed sheet comes back from Excel or LibreOffice:**
   - a UTF-8 BOM on the header;
   - `fault_found` written as `1.0`, `TRUE`, `oui` or `yes`.

   It must score, not crash. The test is in Task 6.
4. **Fewer stations are flagged than "Ranked stations" asks for.** The top group is the flagged stations first, then the next candidates. The key's `flagged` column says which is which. The test is in Task 6.
5. **Replaying yesterday while the collector is live.** The badge and the printed sheet must show the replayed poll's age and say "replay". The test is in Task 3.

---

### Task 1: One definition of the round in `detect.py`

**Files:**
- Modify: `velib/config.py`, by adding the constant
- Modify: `velib/detect.py`: `gap_persistence`, `rank_stations`, `certainty_frame` and `flagged`, plus the new helpers
- Modify: `velib/rebalance.py`, which takes `MAX_POLL_MINUTES` from config
- Test: `tests/test_detect.py`

**Interfaces:**
- Produces:
  - `config.MAX_POLL_MINUTES = 5.0`. Remove the local copy from `rebalance.py` and refer to `config.MAX_POLL_MINUTES` there.
  - `detect.DEFAULT_MIN_DOCKS = 5` and `detect.DEFAULT_MIN_PERSIST = 3`.
  - `detect.FLAG_TOLERANCE = 1e-9` and `detect.meets(value: float, line: float) -> bool`, which returns `value >= line - FLAG_TOLERANCE`.
  - `detect.gap_runs(snapshots, min_gap=1) -> DataFrame` is indexed by `station_id`, with the columns `persistence` (int, the trailing polls in a row with `gap >= min_gap`) and `held_since` (the Timestamp of the first poll of that run, or NaT when `persistence == 0`). A run ends at a poll with `gap < min_gap`, or where the time to the next poll is more than `config.MAX_POLL_MINUTES`.
  - `detect.gap_persistence(snapshots, min_gap=1) -> Series` becomes `gap_runs(...)["persistence"]`, keeping the name `persistence`.
  - `rank_stations` adds the mark `dark` to `flags` when `bikes == 0 and docks_free == 0 and capacity > 0`. Its final sort must be stable over a `station_id`-ascending frame, so that ties no longer depend on input row order. Sort by `station_id` first, then by `["_renting", "score"]` with `kind="stable"`.
  - `detect.is_dark(frame) -> Series[bool]`, from `flags`. `detect.is_out_of_service(frame) -> Series[bool]` is `not_renting` or `dark`.
  - `certainty_frame(..., as_of=None, persist_gap=1)` passes `persist_gap` into `gap_runs`. `CERTAINTY_COLUMNS` gains `"held_since"`.
  - `flagged(frame, min_persist, min_docks=None, confidence=None)` is `renting & ~dark & held & enough`, and uses `meets()` for the confidence branch.
  - `detect.round_candidates(frame, by_score=False) -> DataFrame` keeps the rows where `~is_out_of_service`. It sorts them stably from `station_id` order by `["broken_estimate", "likelihood"]` descending, or by `["likelihood", "broken_estimate"]` when `by_score` is set.
  - `detect.dispatch_round(frame, min_persist, min_docks=None, confidence=None) -> DataFrame` is `round_candidates(frame, by_score=confidence is not None)` restricted to `flagged(...)`.

- [ ] **Step 1: Write the failing tests** in `tests/test_detect.py`, using the existing `snap()` and `frame()` helpers.
  - `test_a_one_poll_spike_is_not_held`: gaps 1, 1, 5 (bikes 10, docks 9, then docks 5, capacity 20, polls at 0, 1 and 2 min). The test asserts `gap_runs(s, min_gap=5).loc["1","persistence"] == 1`, and that `flagged(certainty_frame(s, ev, {}, persist_gap=5), 3, min_docks=5)` is all False.
  - `test_a_collection_break_ends_the_run`: gap 6 at minutes 0, 1 and 2, then gap 6 at minutes 120 and 121. The test asserts `persistence == 2` and `held_since == ts at 120`.
  - `test_held_since_is_the_first_poll_of_the_run`: gap 0 at minute 0, gap 5 at minutes 1, 2 and 3. The test asserts `held_since == ts at 1`.
  - `test_a_dark_station_is_marked_and_never_flagged`: capacity 20, bikes 0, docks 0, renting, 3 polls. The test asserts `"dark" in flags`, that `is_dark` is True, and that `flagged(..., 3, min_docks=5)` is False.
  - `test_a_zero_bike_station_with_free_docks_can_be_flagged`: capacity 20, bikes 0, docks 10, 3 polls, persist_gap 5. The test asserts the station is flagged.
  - `test_dispatch_round_orders_by_unaccounted_docks_then_likelihood` and `test_dispatch_round_orders_by_likelihood_in_analyst_mode`.
  - `test_meets_absorbs_float_noise`: the test asserts `detect.meets(0.5999999999999999, 0.6)`.
  - `test_ranking_ties_do_not_depend_on_row_order`: build two stations with equal gaps, rank the frame and its reversed copy, and assert the same `station_id` order.
  - The existing `test_gap_persistence_*` tests must pass unchanged, because the default `min_gap=1` keeps their meaning.

- [ ] **Step 2: Run them and confirm they fail.** Run `uv run --offline --no-project --with-requirements requirements.txt python -m pytest tests/test_detect.py -q`. Expected: the new tests fail with `AttributeError` or with assertion errors.

- [ ] **Step 3: Implement the Interfaces above** in `config.py`, `detect.py` and `rebalance.py`. Update the docstrings of `gap_persistence`, `certainty_frame` and `rank_stations` so they describe the new behaviour. In particular, the `certainty_frame` docstring must keep its note that `rates` are fitted over the whole window.

- [ ] **Step 4: Run the full suite.** Expected: everything passes. If a `test_rebalance` or `test_ui` test referenced `rebalance.MAX_POLL_MINUTES`, point it at `config.MAX_POLL_MINUTES`.

- [ ] **Step 5: Commit.** `git commit -am "fix(detect): hold the stated threshold, set dark stations aside, one round order"`

---

### Task 2: Station explanations follow the rule

**Files:**
- Modify: `velib/ui.py`, in `flag_reasons` and `flag_reasons_html`
- Test: `tests/test_ui.py`

**Interfaces:**
- Consumes: `held_since` and the `dark` flag from Task 1, and `detect.meets`.
- Produces: `flag_reasons(...)` keeps its signature. `figures["since"]` now comes from `station["held_since"]` through `_since_day(held_since, first_poll, now)`, and is set only when the station is flagged and `held_since` is not NaT. `figures["docks"]`, the per-dock spells line, still comes from `flagged_since`.

- [ ] **Step 1: Write the failing tests** in `tests/test_ui.py`. Follow the existing station-row fixtures there, and add `held_since` to them.
  - `test_since_is_when_the_threshold_was_reached`: a flagged station whose `held_since` is 10 minutes before `now`, and whose `flagged_since` holds a dock from two days earlier. The test asserts that `figures["since"]` is the short "since HH:MM" form for the `held_since` time, not "since at least …".
  - `test_the_unaccounted_card_does_not_repeat_itself`: in `flag_reasons_html` output for a flagged station with a `since`, the "since …" text appears exactly once.
  - `test_a_dark_station_explains_itself`: flags `"dark"`. The test asserts that the single check is labelled `"Station dark"`, that its text contains `"no bikes and no free docks"`, and that `met is False`.
  - `test_suspicion_at_the_line_reads_as_met`: `likelihood = 0.5999999999999999` and `confidence = 0.6`. The test asserts the Suspicion check has `met is True` and that its text says "at or above".

- [ ] **Step 2: Run them and confirm they fail.** Run the `tests/test_ui.py` command above. Expected: the 4 new tests fail.

- [ ] **Step 3: Implement.**
  - In `flag_reasons`, put a `dark` branch next to the `not_renting` branch. Test `not_renting` first, so a station that is both reads as out of service. The dark check reads: `("Station dark", "The station reports no bikes and no free docks, so every dock is unaccounted for. That is the station, not its bikes, so it is not on the round. The operator should check it.", False)`.
  - Use `detect.meets` for every suspicion-versus-line comparison in both functions.
  - In `flag_reasons_html`, the plain-rule footer line is always `"{✓|✗} held {held} min · needs {min_persist} min"`. Delete the branch that repeats `since`.

- [ ] **Step 4: Run the full suite.** Expected: everything passes.

- [ ] **Step 5: Commit.** `git commit -am "fix(ui): date a flag from when it met the rule; explain dark stations"`

---

### Task 3: The detector page uses the shared round

**Files:**
- Modify: `views/detector.py`
- Test: `tests/test_app.py`, adding a detector AppTest, and `tests/test_ui.py` if a `round_sheet_html` assertion is needed

**Interfaces:**
- Consumes: from Task 1, `certainty_frame(persist_gap=…)`, `dispatch_round`, `round_candidates`, `is_dark` and `is_out_of_service`, plus Task 2's explanations.

- [ ] **Step 1: Write the failing tests** in a new file, `tests/test_detector_page.py`. Run `AppTest.from_file("views/detector.py")` against a small synthetic Paris snapshot set written to a `tmp_path` `SNAPSHOT_DIR`. Monkeypatch `poller.SNAPSHOT_DIR`, the way `test_rebalance.py::test_the_rebalancing_page_renders` points its page at fixture data. The set has these stations:
  - A: renting, gap 6 for 4 polls.
  - B: renting, gap 1, 1, then 6, so it is not held.
  - C: renting and dark.
  - D: not renting and dark.
  - E: renting, bikes 0, docks 10, gap 10 for 4 polls.

  Tests:
  - `test_the_round_lists_only_held_non_dark_stations`: the lede says "2 stations to visit" (A and E).
  - `test_dark_and_closed_stations_are_listed_once_as_outages`: the "Full ranking" expander's outage table holds C and D once each.
  - `test_the_full_ranking_keeps_zero_bike_stations`: E is in the main table.
  - `test_a_replay_says_so_and_shows_its_own_age`: set `det_follow` to False and pick the first poll. The test asserts the header scope contains `"replay"` and that the badge text is the first poll's age, not the latest poll's age.

- [ ] **Step 2: Run them and confirm they fail.** Run `…pytest tests/test_detector_page.py -q`. Expected: they fail, because the lede currently counts B and C, and the replay is not labelled.

- [ ] **Step 3: Implement in `views/detector.py`.**
  - Build `cf` with `persist_gap=1 if by_score else int(min_docks)`.
  - Build `flagged_df` with `detect.dispatch_round(...)`, and compute `flagged` from the same mask.
  - Set `out_of_service = detect.is_out_of_service(cf)`. The map draws dark stations with the existing hollow ring. The map caption reads "Hollow ring: out of service or dark ({n})".
  - Replace the "Closest to the flag rule" fallback with `detect.round_candidates(cf, by_score)`.
  - Set `badge = ui.freshness(as_of)`. When `as_of != times[-1]`, the scope reads `"…, replaying the poll of {local:%d %b %H:%M} (Paris time)"`, and the sheet title reads `"Round, replay of the poll of …"`.
  - `render_round` receives the whole ordered round. Walking order is computed over the whole round. The page shows the first `ROUND_LENGTH` rows, the sheet gets every row, and the caption becomes `"{n} more on the printed sheet and in the full ranking below."`.
  - Name the download files with `config.local(as_of)`.
  - In "Full ranking", drop the second `rank_stations` call. The main table and the CSV are `round_candidates(cf, by_score)` with the existing display columns plus `persistence` and `is_flagged`. The outage table, headed "Out of service or dark", is `cf[out_of_service]` with Station, Docks and Unaccounted, plus a Reason column of "not renting" or "dark".
  - In the Method expander, add one sentence on dark stations, and say that a break in collection of more than 5 minutes restarts the count.

- [ ] **Step 4: Run the full suite.** Expected: everything passes, including `tests/test_app.py`.

- [ ] **Step 5: Commit.** `git commit -am "fix(detector): one round for map, sheet and ranking; label replays"`

---

### Task 4: The validation rankings stop leaking

**Files:**
- Modify: `velib/validate.py` (`evaluate`, `rank_by_gap`) and `velib/backtest.py` (`_by`)
- Test: `tests/test_validate.py`, `tests/test_backtest.py`

**Interfaces:**
- Produces:
  - `validate.evaluate`'s "gap only" row becomes `detect.rank_stations(snapshots, events, rates, weight_gap=1.0, **kwargs)`. This is exactly `CURRENT_ORDERING`, so the two tables agree.
  - `rank_by_gap` is deleted. Replace its test with the reproducibility test below.
  - "staleness only" sorts renting stations first, then `staleness` descending, stably from `station_id` order.
  - The random baseline is computed over labelled stations that are both in `combined` and renting.
  - `backtest._by` puts renting stations first.

- [ ] **Step 1: Write the failing tests.**
  - `test_gap_only_equals_the_current_ordering`: on a fixture with tied gaps, the test asserts `evaluate(...)` "gap only" == `precision_at_k(rank_stations(..., weight_gap=1.0), labels, k)`, for both `weight_gap=0.5` and `weight_gap=1.0` passed to `evaluate`.
  - `test_staleness_only_never_ranks_a_closed_station_first`: a not-renting station with the highest staleness is not in the top k while k or more renting stations exist.
  - `test_random_baseline_excludes_closed_stations`: 2 renting stations, 1 labelled faulty, and 1 not-renting faulty station. The test asserts random = 0.5.
  - `test_alternative_orderings_keep_closed_stations_last`, in `test_backtest.py`, for every entry in `ORDERINGS`.

- [ ] **Step 2: Run them and confirm they fail.** Run `…pytest tests/test_validate.py tests/test_backtest.py -q`.

- [ ] **Step 3: Implement the Interfaces above.** Keep the comment explaining why "staleness only" ranks on the raw column.

- [ ] **Step 4: Run the full suite.** Expected: everything passes.

- [ ] **Step 5: Commit.** `git commit -am "fix(validate): gap only is the shipped ranking; closed stations stay out of baselines"`

---

### Task 5: Score the round as dispatched

**Files:**
- Modify: `velib/backtest.py`, adding `score_dispatch` and extending `save_report`
- Modify: `views/validation.py`, adding a new section and lede and a caption fix
- Test: `tests/test_backtest.py`, and a new `tests/test_validation_page.py`

**Interfaces:**
- Consumes: from Task 1, `certainty_frame(persist_gap=…)`, `dispatch_round`, `round_candidates`, `is_dark`, `DEFAULT_MIN_DOCKS` and `DEFAULT_MIN_PERSIST`. From `validate`, `label_stations` and `baseline_random`.
- Produces:
  - `backtest.DISPATCH_COLUMNS = ("cutoff", "flagged", "hits", "units", "random", "dark")`.
  - `backtest.score_dispatch(snapshots, events, cutoffs, min_docks=detect.DEFAULT_MIN_DOCKS, min_persist=detect.DEFAULT_MIN_PERSIST, alpha=demand.DEFAULT_ALPHA) -> DataFrame` returns one row per cut-off:
    - `flagged`: the size of the round;
    - `hits`: stations in the round with a disabled bike;
    - `units`: disabled bikes in the round;
    - `random`: `baseline_random` over the labelled `round_candidates` stations;
    - `dark`: renting dark stations set aside.

    It uses `weight_gap=1.0` and `persist_gap=min_docks`.
  - `save_report` also writes `backtest_dispatch.parquet`, on the same `freq` cut-offs as "cutoffs".

- [ ] **Step 1: Write the failing tests.**
  - `test_dispatch_scores_the_flagged_round_only`: there are three stations. One has gap 6 held for 3 polls and is labelled disabled. One has gap 6 for 1 poll. One is dark and labelled not disabled. The test asserts that one row has `flagged == 1`, `hits == 1` and `dark == 1`.
  - `test_dispatch_cannot_see_after_its_cutoff`: this mirrors `test_a_cutoff_cannot_see_labels_from_after_it`.
  - `test_the_report_is_saved_where_the_page_reads_it`: extend the existing test to expect `backtest_dispatch.parquet`.
  - `test_the_validation_page_renders`: an AppTest of `views/validation.py` against `tmp_path` reports from `save_report` on the `test_backtest.py` fixture. The test asserts there is no exception, and that the lede contains `"of the stations on the round"`.

- [ ] **Step 2: Run them and confirm they fail.**

- [ ] **Step 3: Implement.** On the page:
  - `load_report` and `paths` include `"dispatch"`. When `backtest_dispatch.parquet` is missing, show the existing `st.info` that tells people to re-run `--save`.
  - The lede reads: `"On the round the app sends out, {pooled:.0%} of the stations on the round held a disabled bike ({lift:.1f}× random), over {n} checks. Ranked by dock gap alone, the top {K} reach {top:.0%}."` Here `pooled = hits.sum() / flagged.sum()` and `lift = hits.sum() / (flagged * random).sum()`.
  - Add a new subsection, "The round as dispatched", before "Precision at each check". It holds a one-row table with these columns:
    - Checks;
    - Stations per round (mean);
    - Share with a disabled bike (pooled);
    - Mean per check;
    - Times random;
    - Bikes reached per round;
    - Dark stations set aside per check.

    Under the table: `st.caption("The rule: at least {min_docks} unaccounted docks for {min_persist} polls, renting, and not dark. Rounds are small at night, so one check can swing a lot; the pooled share weighs every station once.")`
  - Retitle "Precision at each check" to "Top {K} by dock gap, at each check (benchmark)".
  - Replace the false caption in "Order of the round" with: "Ordering by unaccounted docks reaches the most disabled bikes. It was chosen on 1–2 Oct and confirmed on 3–4 Oct."
  - Add a bullet to "Limits of this test": "**Dark stations were set aside after looking at 1–4 Oct.** None of the 27 dark flags held a disabled bike. The rule is confirmed only once it holds on days collected later."

- [ ] **Step 4: Run the full suite.**

- [ ] **Step 5: Commit.** `git commit -am "feat(validation): score the round the app dispatches"`

---

### Task 6: A field walk that cannot be mis-scored

**Files:**
- Modify: `velib/fieldwork.py` (`build_walk`, `score_walk`, and the column tuples)
- Modify: `views/validation.py`, the Field check section
- Test: `tests/test_fieldwork.py`, `tests/test_validation_page.py`

**Interfaces:**
- Consumes: from Task 1, `certainty_frame`, `flagged`, `round_candidates` and `is_out_of_service`.
- Produces:
  - `SHEET_COLUMNS` and `KEY_COLUMNS` both start with `"walk"`. `KEY_COLUMNS` also gains `"flagged"`.
  - `build_walk(ranked, n_top=10, n_control=10, seed=None, walk="")` sets `walk` on every row of both files. `ranked` arrives already in round order, with a boolean `flagged` column. If the column is absent it defaults to False. Controls are drawn only from rows after the top group that are not out of service.
  - `score_walk(results, key) -> dict` keeps its return keys and raises `ValueError` with a plain message in each of these cases:
    - a missing `walk_id` or `fault_found` column;
    - `results.walk` ≠ `key.walk`, when both are present and non-blank;
    - a `walk_id` that is not in the key;
    - a `station_code` that differs from the key's `station_id` for its `walk_id`;
    - a `fault_found` value outside the accepted set.

    The accepted values, case-insensitive and stripped, are: `1, 1.0, yes, y, true, oui` → 1; `0, 0.0, no, n, false, non` → 0; blank or NaN → not visited. Several rows for one `walk_id` collapse to a single visit, scored as the max.
  - On the page, `paris_ranking(mtime) -> (ordered, as_of)` builds `cf = certainty_frame(..., weight_gap=1.0, persist_gap=DEFAULT_MIN_DOCKS)` and sets `cf["flagged"] = flagged(cf, DEFAULT_MIN_PERSIST, min_docks=DEFAULT_MIN_DOCKS)`. `ordered` is `round_candidates(cf)` sorted stably with `flagged` first. The walk id is `f"paris-{config.local(as_of):%Y%m%d-%H%M}-s{seed}"`.

- [ ] **Step 1: Write the failing tests** in `tests/test_fieldwork.py`. The existing `ranked()` fixture gains a `flagged` column.
  - `test_controls_never_include_closed_or_dark_stations`;
  - `test_both_files_carry_the_walk_id`;
  - `test_scoring_refuses_a_key_from_another_walk`;
  - `test_scoring_refuses_a_sheet_whose_stations_do_not_match_the_key`;
  - `test_scoring_reads_spreadsheet_style_verdicts`, using `"1.0"`, `"TRUE"`, `"oui"`, `"no"` and `""`;
  - `test_scoring_counts_a_station_once_however_many_bikes_were_logged`: two rows for W01 with 1 and 0 → `n_top == 1` and `top_hit_rate == 1.0`;
  - `test_scoring_refuses_an_unreadable_verdict`, using `"maybe"`;
  - `test_a_short_round_is_topped_up_and_marked`: 3 flagged rows and `n_top=5` → the key's `flagged` is True for exactly 3 of the top group.
  - In `tests/test_validation_page.py`, `test_uploading_a_sheet_needs_its_key`: the page shows two uploaders, labelled "Completed field sheet (CSV)" and "Its key (CSV)", and nothing is scored until both are given.

- [ ] **Step 2: Run them and confirm they fail.**

- [ ] **Step 3: Implement the Interfaces above.**
  - Read both uploads with `pd.read_csv(upload, encoding="utf-8-sig", dtype=str)`.
  - Catch `ValueError` and show it with `st.error`.
  - Add one caption line: "Score against the key you downloaded with this sheet. A key built now would come from a different poll."

- [ ] **Step 4: Run the full suite.**

- [ ] **Step 5: Commit.** `git commit -am "fix(fieldwork): walk the round, score against its own key"`

---

### Task 7: Signal colours legible as text

**Files:**
- Modify: `velib/themes.py`, adding the ink helper, the CSS variables and the four text rules
- Test: `tests/test_themes.py`

**Interfaces:**
- Produces: `themes.ink(colour: str, theme) -> str`, a hex colour. It returns `colour` if `contrast(colour, ground) >= 4.5` and `contrast(colour, surface) >= 4.5`. Otherwise it mixes `colour` towards `theme.text` in steps of 0.05 until both pass. The CSS emits `--caution-ink`, `--note-ink` and `--fault-ink`. The text rules `.vround .gap`, `span.vmeter-gap`, `span.vmeter-silence` and any `color:var(--fault|caution|note)` used on text switch to the `-ink` variables. Fills, dots and hatches keep the signal colours.

- [ ] **Step 1: Write the failing test.** `test_signal_text_is_legible_on_every_surface`, parametrised over `ALL`, for caution, note and fault: assert `contrast(ink(c), ground) >= 4.5` and `contrast(ink(c), surface) >= 4.5`. Also assert that the theme's CSS contains no `color:var(--caution)`, `color:var(--note)` or `color:var(--fault)`.
- [ ] **Step 2: Run it and confirm it fails.**
- [ ] **Step 3: Implement `ink`** and switch the text rules over.
- [ ] **Step 4: Run the full suite.**
- [ ] **Step 5: Commit.** `git commit -am "fix(themes): text in signal colours meets WCAG AA"`

---

### Task 8: Rebalancing spells end at a collection break

**Files:**
- Modify: `velib/rebalance.py`, in `spells`
- Test: `tests/test_rebalance.py`

- [ ] **Step 1: Write the failing test.** `test_a_collection_break_ends_a_spell`: one station is empty at minutes 0, 1 and 2, then empty at minutes 360 and 361. The test asserts two `EMPTY` spells, and that the longest is at most 3 minutes.
- [ ] **Step 2: Run it and confirm it fails.**
- [ ] **Step 3: Implement.** Start a new run where the time since the station's previous poll is more than `config.MAX_POLL_MINUTES`, in addition to the existing state and station breaks. Update the docstring.
- [ ] **Step 4: Run the full suite.**
- [ ] **Step 5: Commit.** `git commit -am "fix(rebalance): a break in collection ends a spell"`

---

### Task 9: Regenerate the evidence and correct the claims

**Files:**
- Regenerate: `data/backtest_*.parquet`, with `uv run --offline --no-project --with-requirements requirements.txt python -m velib.backtest --save`
- Modify: `README.md` (root), `velib-explorer/README.md`, `docs/validation-log.md` (append only), `docs/superpowers/plans/2026-11-05-improvement-plan.md`
- Regenerate, if it changed visibly: `docs/images/validation.png`, `docs/images/detector.png` and `docs/images/station-why.png`, the way the 2026-11-05 README screenshots were made

- [ ] **Step 1: Run `--save`** and print the means from the four tables: dispatch pooled, mean per check, lift, and dark per check; the gap-only, staleness-only and random means; and the orderings. The expected values are close to Background: dispatch pooled about 93%, and the top 20 about 92%. The random and staleness-only values shift a little because of Task 4. Record the exact numbers.
- [ ] **Step 2: Append a dated entry to `docs/validation-log.md`** ("2026-11-22: score the round as dispatched"). It covers:
  - the review findings Tasks 1, 4 and 5 address;
  - the before and after tables from Step 1;
  - the dark-station rule;
  - the note that the dark-station rule was chosen on 1–4 Oct and awaits A2.
- [ ] **Step 3: Update the root README.**
  - The "Does it work?" table leads with the dispatched round: pooled share, × random, and stations per round. The top 20 stays as a second row labelled as the benchmark.
  - Add one sentence under "The idea in one line": "It catches bikes and docks the feed has already taken out of service. A broken bike the feed still counts as available leaves no gap."
  - Update the test count to the new total.
- [ ] **Step 4: Update `velib-explorer/README.md`.**
  - Replace "recomputed as of that moment" with: "recomputed as of that moment, except the rental rates behind staleness, which use every rental collected".
  - Bring the backtest numbers in line with the root README.
- [ ] **Step 5: Update the A2 freeze list in the 2026-11-05 plan.** It must match what now ships: `weight_gap = 1`, absolute-gap order, at least 5 unaccounted docks for 3 polls, dark stations set aside, and scoring by `score_dispatch` beside the top-20 benchmark.
- [ ] **Step 6: Run the full suite.** Record the count in the README if it differs.
- [ ] **Step 7: Commit.** `git commit -am "docs: headline the dispatched round; log the 2026-11-22 fixes"`
