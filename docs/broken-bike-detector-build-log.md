# SDD ledger — plan: docs/superpowers/plans/2026-09-29-broken-bike-detector.md

Spec: docs/superpowers/plans/2026-09-29-broken-bike-detector-spec.md (read, reachable)
Branch: velib-explorer (feature branch, not main)

## Pre-flight conflict scan

### Interface pairs (tasks sharing a file or contract)

| Producer | Consumer | Produces vs consumes | Finding |
|---|---|---|---|
| T1 feeds.SNAPSHOT_COLUMNS | T2,3,5,6,9 | column tuple, order fixed | agree |
| T1 feeds.snapshot_schema() | T2 (declared) | pyarrow schema | **CONFLICT** — T2 declares it consumes this but poller.py never calls it; dead code a reviewer will flag |
| T1 feeds.fetch_snapshot | T2 poll_once | (city, now, opener) -> frame | agree |
| T2 poller.load_snapshots | T3,5,6,7,8 | frame in snapshot schema | agree |
| T3 rentals.EVENT_COLUMNS | T4 demand | event frame | agree |
| T3 KIND_CLEAN/AMBIGUOUS/STALE | T4 demand._usable | string constants, imported not duplicated | agree |
| T3 infer_events default | T4,5,6,7,8,9 | require_fresh=False after correction | agree (fixed pre-dispatch) |
| T4 demand.rate_lookup | T5 detect | dict[(station_id:str, hour:int)] -> float | agree |
| T5 detect.RANKING_COLUMNS | T6,7,8,9 | ranking frame | agree |
| T5 rank_stations(weight_gap) | T6 evaluate, T8 sweep | same parameter name and meaning | agree |
| T6 evaluate(**kwargs) | T7 page, T8 sweep | pops weight_gap, forwards min_bikes | agree, no duplicate-kwarg path |
| T7 page imports | T9 modifies import line | `from velib import detect, ui, validate` -> adds fieldwork | agree, T9 states the edit |
| T9 build_walk | T7 page | (sheet, key) tuple | agree |

### Per-task self-consistency

| Task | Tests vs code vs files | Finding |
|---|---|---|
| T1 | 12 tests, all against parse_paris/parse_lyon/CITIES | agree |
| T2 | 8 tests; monkeypatches SNAPSHOT_DIR module attr, code reads it at call time | agree |
| T3 | 12 tests; require_fresh default now False, two tests cover both modes | agree |
| T4 | 10 tests; censoring + shrinkage both covered | agree |
| T5 | 13 tests incl. label-leak guard | **CONFLICT** — `.groupby().last()` is column-wise and can mix rows |
| T6 | 8 tests; base-rate baseline present | same `.last()` issue in label_stations |
| T7 | page only, smoke-tested | agree |
| T8 | 3 tests | agree |
| T9 | 11 tests | **RISK** — shuffle test is seed-dependent, may flake |

### Rulings

Ruling: T1/T2 snapshot_schema — poller.append_snapshot MUST pass it to to_parquet
rather than leaving it unused. Not merely to avoid a dead-code finding: Paris
disabled_bikes is always null, so without an explicit schema pyarrow may write
that column as null-typed on a Paris-only day and break concat in
load_snapshots. Cost if wrong: an unnecessary kwarg. Cost if omitted: silent
dtype corruption across days.

Ruling: T5/T6 latest-row selection — replace
`sort_values("ts").groupby("station_id", as_index=False).last()` with
`sort_values("ts").drop_duplicates(subset="station_id", keep="last")` in BOTH
detect.rank_stations and validate.label_stations. GroupBy.last() takes the last
non-null value per column independently, so a row can be assembled from several
timestamps. drop_duplicates takes the whole latest row. Cost if wrong: none, it
is strictly more correct.

Ruling: T9 shuffle test — the assertion is correct in intent (the sheet must not
be ordered top-then-control). If seed 7 happens to produce a passing-by-accident
or failing order, the implementer picks a seed where the intent holds rather than
weakening the assertion. Cost if wrong: a seed change, no behaviour change.

Ruling: T2 gitignore — `velib-explorer/data/` is already ignored, so the
snapshots line is redundant; poller.log and poller.pid are not. Add only those
two. Cost if wrong: a redundant ignore line.

## Execution

Task 1: complete (commits d17a858..e1b7b88, review clean — spec OK, quality approved)
Task 1: minor (deferred): parse_paris type-split-recovery heuristic is undocumented in the brief, though commented in place
Task 1: resolved ⚠️ — reviewer could not verify live-feed numbers from the diff; controller verified independently pre-plan (Lyon gap/label 2.05) and implementer reported 1.99. Not a gap.

Task 2: DONE_WITH_CONCERNS — implementer reported a ~19 min actual interval against 120 s configured, attributed to macOS throttling.
Task 2: controller investigation — poll_once measured at 0.8 s; loop sleep math verified correct; process alive with `--interval 120`; pmset shows no system sleep (PreventUserIdleSystemSleep=1, display on). Observed intervals: 13:00->13:19 = 19 min, 13:19->13:21 = 2 min.
Task 2: Ruling: the 19-minute gap is not a throttled loop interval. The code is provably correct (0.8 s poll, correct sleep arithmetic) and the very next interval was exactly 2 minutes. The most likely cause is the 13:00 line coming from a separate short-lived invocation during the implementer's testing, not from the running loop. Treat the cadence as working, keep watching it across tasks, and if intervals drift again over a longer window, move the poller to a launchd agent (immune to App Nap) rather than nohup. Cost if wrong: sparser data than planned, which degrades Task 4's demand estimates and Task 6's precision but breaks nothing structurally; detectable at Task 3 Step 5 from the share of clean intervals.
Task 2: cadence confirmed OK — 13:19->13:21->13:23, three consecutive exact 2-minute intervals. Ruling above stands; no launchd move needed.
Task 2: review — spec OK, quality Needs work. Critical: to_parquet overwrite is not atomic, a mid-write kill destroys a whole day and poll_once's broad except then swallows the read failure forever. Important: append_snapshot groups by day only then takes city from the first row, so a multi-city frame all lands in one city's file.
Task 2: resolved ⚠️ — ts is datetime64[us, UTC], tz-aware, so .dt.date buckets by UTC day correctly. Not a gap.
Task 2: minor (deferred): append_snapshot returns only the last day's path for a multi-day frame.
Task 2: fix round 1/5 dispatched (resumed original implementer adc0c35)
Task 2: fix round 1/5 (2 addressed, 0 open; commits d5ebaef..2fa0480)
Task 2: minor (deferred): temp filename is PID-based, would need a uniquifier if concurrent appends per city/day were ever introduced
Task 2: complete (commits e1b7b88..2fa0480, review clean)

Task 3: review — spec OK, quality Needs work. Critical: infer_events groups by station_id alone; 225 station ids collide between Paris and Lyon (verified by controller against live data: paris 1519, lyon 465, 225 shared). Originates in the plan's own Task 3 code, not an implementer deviation.
Task 3: Ruling (PLAN-WIDE, carry into Tasks 4, 5, 6): station_id is unique only within a city, never across cities. Every grouping keyed on station_id alone is wrong. Fix by grouping on ["city", "station_id"] wherever a groupby occurs — rentals.infer_events, demand.estimate_rates, detect.spells, detect.rank_stations, validate.label_stations. Do NOT restructure the schema or add a composite key column: Tasks 1 and 2 are committed and reviewed, and every current consumer is single-city (ui.load_snapshot_data is per city, Lyon validation is Lyon-only), so the collision is a latent landmine rather than a live wrong answer. Where a plain dict key is unavoidable (demand.rate_lookup's (station_id, hour)), keep the 2-tuple and document the single-city precondition rather than widening the interface. Cost if wrong: if some later caller does concat both cities, a 3-tuple key would have been needed and the grouping fix alone leaves rate_lookup ambiguous — detectable because the two cities' rate tables would have to be built separately anyway.
Task 3: minor (deferred): previous["is_renting"] is NaN for each group's first row and astype(bool) makes it True; harmless only because that row is dropped later by the t_start.notna() filter.
Task 3: minor (deferred): test_a_capacity_change_is_ambiguous is caught by the conservation check alone, so the independent capacity_changed flag has no direct coverage.
Task 3: fix round 1/5 dispatched (resumed implementer aedc35e)
Task 3: fix round 1/5 (1 addressed, 0 open; commit 2ea6ed5)
Task 3: controller process note — 2ea6ed5 is mislabelled "fix(plan)" but also carries rentals.py and test_rentals.py, because the controller ran git commit while the implementer had code staged concurrently. Outcome correct, label wrong. Do not run git commit while a subagent is mid-task.
Task 3: controller verified independently — full suite 89 passed; reverting the grouping makes the new cross-city test fail, so it is a genuine guard.
Task 3: complete (commits 2fa0480..2ea6ed5, review clean)

Task 4: DONE_WITH_CONCERNS — implementer deviated from the brief's shrinkage-test fixture.
Task 4: Ruling: the deviation is correct and approved. The plan's fixture set Busy to 10 rentals/hour and Thin to 1 rental in 6 min, both raw_rate 10.0/hr, making the global mean exactly 10.0. The Gamma-Poisson posterior (r + alpha*mean)/(h + alpha) equals 10.0 identically when raw_rate == mean, so the plan's `assert thin["rate"] < 10.0` was unsatisfiable for any correct implementation and any alpha. Controller verified numerically: original fixture gives thin shrunk = 10.0000 (assert False); implementer's Busy=2/hr gives mean 2.0792, thin shrunk 2.2345 (assert True). Third plan defect found by the loop. Cost if wrong: none — the amended fixture tests strictly more than the original could.
Task 4: resolved ⚠️ — bikes_start is non-negative and non-null in real data (paris 0..76, lyon 0..39, zero negatives, zero nulls), so _usable's fillna(0) > 0 is sound. Not a gap.
Task 4: complete (commits 2ea6ed5..6baab58, review clean)

Task 5: DONE_WITH_CONCERNS — implementer changed the staleness rate lookup from the spell-END hour (as the brief specified) to the spell-START hour, because the brief's version made test_weight_shifts_the_ranking_between_the_two_signals fail when the observation window crossed an hour boundary.
Task 5: Ruling: accept the spell-start change (demand accrues from when the spell began, so it is at least as defensible as the brief's choice), BUT it exposes a worse defect the implementer did not fix and the brief did not anticipate. A missing (station_id, hour) key in the rates table silently returns 0.0 from staleness_score, which reads as "not suspicious at all". Measured on live data: 12% of Lyon and 11% of Paris stations currently score staleness 0, with the rate table holding only hour 13. "We have no demand data for this hour" and "this station has no demand" are completely different statements and are currently indistinguishable. This will bite hardest on a mechanic's morning round, where an overnight spell starts in a sparsely observed hour. Require a documented fallback: exact (station, hour) -> that station's mean rate across observed hours -> global rate -> 0.0 only when nothing is known at all. Also the staleness_score docstring still says "the hour the spell ends in", now contradicting the code. Cost if wrong: a fallback rate is an estimate and could make a genuinely idle station look slightly suspicious; far preferable to blanket blindness, and Task 6's validation will measure which is better.
Task 5: fix round 1/5 dispatched (resumed implementer a2ccf39)
Task 5: review — spec ❌ (one item), quality Approved with one Minor. Spec violation: `if age > 60:` at detect.py:189 is a bare magic number, violating the global constraint that every threshold be a named constant. Inherited from the brief's own code.
Task 5: resolved ⚠️ — demand.rate_lookup returns a plain dict and rank_stations wraps it in RateTable; integration verified live on Lyon (402 ranked). Not a gap.
Task 5: Ruling (affects TASK 6, not Task 5): the reviewer is right that weight_gap=0.0 does not purely isolate staleness, because score = blended * suspect_bikes and suspect_bikes = bikes + gap_positive, so gap magnitude leaks into every variant. Measured corr(gap_positive, suspect_bikes) = 0.267 on live Lyon data, so the leak is real but modest. This matters because Task 6 uses weight_gap=1.0 and 0.0 as the "gap only" and "staleness only" BASELINES; a shared gap-derived factor inflates the staleness-only baseline and compresses the apparent difference between methods, which is exactly the comparison the MFP claim rests on. Do NOT change the blend formula in Task 5 — it is the plan's intended combined score and changing it now would invalidate the tests just reviewed. Instead, Task 6's evaluate() must build its two single-signal baselines by ranking on the raw `gap_score` and `staleness` columns directly rather than by calling rank_stations with an extreme weight. Cost if wrong: baselines slightly different from what the plan text describes, in the direction of being stricter; if the combined score wins against these cleaner baselines the claim is stronger, not weaker.
Task 5: fix round 1/5 dispatched (magic number only)
Task 5: fix round 1/5 (1 addressed, 0 open; commit cad1f6b)
Task 5: minor (deferred): weight_gap=0.0 does not purely isolate staleness because suspect_bikes carries gap magnitude — handled in Task 6 by ranking raw component columns, not by changing the blend.
Task 5: complete (commits 6baab58..cad1f6b, review clean)

Task 6: FIRST VALIDATION RESULT (1 hour of Lyon data, 22 polls, 465 stations, base rate 0.409)
  combined        precision@20 0.600  lift 1.475
  gap only        precision@20 0.800  lift 1.967
  staleness only  precision@20 0.250  lift 0.615
  random          precision@20 0.407  lift 1.000
Task 6: controller significance test (binomial, n=20, p=0.409, expected 8.2 hits):
  gap only 16/20 hits, P(>=16 by chance) = 0.0004 -> SIGNIFICANT
  combined 12/20 hits, P(>=12) = 0.067 -> not significant at 0.05
  staleness only 5/20 hits, P(>=5) = 0.957 -> at or below chance
Task 6: Ruling on interpretation: the dock gap alone is a real, statistically significant detector of disabled equipment on this data. Kaspi staleness contributes nothing yet and the 50/50 blend dilutes the working signal. BUT staleness is untested rather than disproven: with a 1-hour window an idle spell can be at most ~1 hour and every demand rate rests on a single hour-of-day, so the signal has not had the conditions it needs. Do not tune weight_gap to chase the gap-only number — that is fitting the test set. Let Task 8's sweep show the curve's shape, re-run as days accumulate, and report the current reading honestly. Cost if wrong: if staleness never contributes even with days of data, the pitch becomes "the dock gap is a significant open-data detector and the Kaspi refinement did not add to it", which is still a defensible MFP result backed by a clean significance test.
Task 6: review — spec OK, quality Needs work. Critical: baseline_random samples the full 465-station labelled population while the detector can only rank 408 (min_bikes filter drops 57 stations with bikes==0). Controller verified: excluded stations' disabled rate 0.298 vs 0.424 for rankable ones; random baseline 0.4076 full vs 0.4225 rankable. Every lift inflated, and the verdict turns on thresholds at 1.2/1.5. Important: label_stations does disabled_bikes.fillna(0), collapsing unknown into a measured zero — harmless on Lyon today, but on Paris (all nulls) it would label every station "no disabled vehicle" and manufacture a validation out of no ground truth.
Task 6: minor (deferred): precision_at_k counts an unlabelled ranked station as a miss.
Task 6: fix round 1/5 dispatched (resumed implementer a6ffebe)
Task 6: fix round 1/5 (2 addressed, 0 open; commit fd85146). Controller verified: baseline_random on the rankable set returns 0.4161 vs true rankable rate 0.4163.
Task 6: Ruling: found a third defect while verifying — baseline_random estimates E[precision@k] by Monte Carlo when it has an exact closed form. Sampling k without replacement from a population with proportion p gives expected precision exactly p, by linearity of expectation. At the default trials=200 the estimator returned 0.4225 against a true 0.4161, a 1.5% error that lands directly in the denominator of every lift, which is judged against thresholds at 1.2 and 1.5. Measured error by trial count: 200 -> +0.98%, 1000 -> -0.37%, 5000 -> -0.51%, 50000 -> +0.04%. Replace the simulation with the analytic population rate. Cost if wrong: none, the analytic value is exact and the simulation was converging to it.
Task 6: observation for the write-up — combined and gap-only converged to equal precision@20 (both 0.7500) minutes after reading 0.70/0.80. With k=20 one station is 0.05 of the metric and the dataset grows every 2 minutes, so these figures are unstable at this sample size. Required a caveat paragraph in docs/validation-log.md.
Task 6: fix round 2/5 dispatched

--- RESUMED after user confirmed execution and asked for subagent parallelism ---
Task 6: fix round 2/5 completed from the interrupted subagent's working-tree changes; controller verified baseline is exact (40 stations, 16 faulty, k=20 -> exactly 0.4) and suite 129 passed; committed 7a3fdad. Scoped re-review dispatched.
Poller: restarted after the user-requested halt; resumed collecting.
Task 7 (page) and Task 8 (sweep) dispatched IN PARALLEL on disjoint file sets. Both instructed NOT to run git add/commit — controller commits each on report with explicit paths, eliminating the index race that caused the mislabelled commit in Task 3.
Task 6: fix round 2/5 (1 addressed, 0 open; commit 7a3fdad). Re-review confirms analytic baseline, exact-equality test with no tolerance band, and the required instability caveat present in docs/validation-log.md.
Task 6: complete (commits cad1f6b..7a3fdad, review clean)
Task 7: complete pending review (commit 6506012, 2 files only — parallel isolation held, Task 8's files untouched). Review dispatched.
Task 8: complete pending review (commit 096d1fa). SWEEP RESULT, Lyon 1.22h / 30 polls / rankable 399 of 465 / base rate 0.416:
  weight_gap 0.00 -> 0.40 (lift 0.98)   0.10 -> 0.45 (1.11)   0.25 -> 0.50 (1.23)
             0.40 -> 0.60 (1.48)        0.50 -> 0.65 (1.60)   0.60 -> 0.80 (1.97)
             0.75 -> 0.80 (1.97)        0.90 -> 0.85 (2.09)   1.00 -> 0.85 (2.09)
  MONOTONIC toward weight_gap=1.0, not peaked. Binomial (n=20, p=0.416): gap only 16/20 p=0.0005; combined 13/20 p=0.030; staleness only 4/20 p=0.989.
Task 8: minor (deferred, flagged by implementer not silently changed): sweep_weights computes lift against the FULL labelled population's base rate while validate.evaluate uses the RANKABLE population, so the two lift columns are not directly comparable. Inherited from the brief's verbatim code.
Task 9: dispatched (field-walk pack).
Task 7: review — spec OK, quality Needs work. Important: the page's dashed baseline line and caption compute the base rate over the FULL labelled population while the "random" bar in the same chart comes from evaluate(), which uses the RANKABLE population. Controller measured on live Lyon: line 0.4086 (n=465) vs bar 0.4192 (n=396), a 2.5% divergence with the line sitting BELOW the bar, flattering the detector. This is the fd85146 bias reintroduced for display.
Task 7: Ruling: the reviewer classed the NaN-lift silent-verdict gap as Minor, which by the skill's rules would keep it out of the fix loop. Overriding: its consequence is that the page renders no verdict at all exactly when data is thinnest, on a page whose stated purpose is not overstating a mixed result. Fixing it in the same round costs nothing. Cost if wrong: one extra branch nobody sees.
Task 7: fix round 1/5 dispatched
Task 7: fix round 1/5 (2 addressed, 0 open). Controller verified base now derives from evaluate()'s random row (rankable pool), hline annotated accordingly, and an explicit st.warning branch exists for a NaN lift.
Task 9: implemented. Controller verified independently: sheet columns carry no score/gap/group/rank/staleness/suspect_bikes/idle_minutes; order is interleaved (T T c c c c c c T T T T T c T c c T T c), not blocked by rank; key retains group/rank/score/gap.
Tasks 7+9 committed together as f7cb1d8 after both subagents edited the same page file concurrently — verified neither clobbered the other, both sections present, import line complete, 143 tests pass, page serves HTTP 200 with no server exception.
Controller live check: streamlit app runs, /Broken_bikes returns 200, end-to-end Paris morning round and blind field sheet both generate real usable output.

OBSERVATIONS FOR THE FINAL REVIEW (not defects, design questions):
 (a) The top-ranked Paris station "Coysevox - Lamarck" carries the not_renting flag. A station already out of service is arguably not a mechanic's priority in the same sense as a renting station with dead docks — consider whether not_renting stations should be demoted or separated rather than merely flagged.
 (b) At weight_gap=1.0 the score is gap_score * suspect_bikes, and gap_score saturates at GAP_SATURATION=6. So large stations rank high on small gaps: "Censier - Santeuil" ranks 6th on a gap of 3 out of 69 docks (4%) because it holds 55 bikes, while "Choiseul - Quatre Septembre" has a gap of 33 out of 44 (75%). Whether the round should be ordered by absolute gap, gap share, or gap x exposure is a real design question the plan never posed.

## 2026-10-01 — restricted collection to a central-Paris study area

Clipped every Paris source to a central-Paris bounding box (`config.REGION`,
lat 48.845–48.875, lon 2.320–2.400, ~arrondissements 1–11) to shrink the data.
The clip lives at the two write-boundaries — `feeds.fetch_snapshot` (detector)
and `build.py` (explorer) — not in the parsers/loaders, so those stay pure and
their unit tests keep testing parsing. **Lyon is explicitly exempt**
(`CityFeed.restrict_to_region = False`): it is the detector's labelled ground
truth, and a Paris box would empty it. Set `REGION = None` to revert.
Task 9: review — spec OK, quality Needs work. Important: build_walk line 44 uses `if take else remainder`, so n_control=0 makes take falsy and returns the ENTIRE remainder as controls — the inverse of the request. Controller confirmed by code inspection (classifier was erroring, so verified by reading rather than executing). Latent only because the page's number_input has min 3.
Task 9: Ruling: also fixing the reviewer's Minor (score_walk difference NaN leaves the page silent with "nan%" metrics). Same override as Task 7 — the consequence is the page going quiet when data is thin, and the Task 7 fix established that principle in the very same commit; leaving the sibling feature inconsistent would be worse than the rule against fixing minors. Cost if wrong: one unused branch.
Task 9: fix round 1/5 dispatched
Task 9: fix round 1/5 (2 addressed, 0 open; commit 73bccbc)
Task 7: complete (commits 7a3fdad..f7cb1d8, review clean)
Task 9: complete (commits 096d1fa..73bccbc, review clean)
ALL 9 TASKS COMPLETE. Final whole-branch review dispatched on opus.

FINAL WHOLE-BRANCH REVIEW (opus): verdict READY with 3 blocking reporting items.
 Blindness CONFIRMED structurally, not just by test: grep shows disabled_* only in feeds.py (parse), validate.py (score) and comments; EVENT_COLUMNS and RATE_COLUMNS both exclude them so nothing carrying a label can reach rank_stations. Tautology risk checked: gap == disabled_bikes + disabled_docks holds for only 63% of Lyon stations, corr(gap, disabled_bikes) = 0.22 — the gap is a noisy reconstruction, not an algebraic restatement of the label.
 Headline REPRODUCED on current data: gap-only precision@20 0.90 vs rankable base 0.43 (lift 2.09), staleness-only 0.10, sweep monotonic 0.55 -> 0.85 with no interior peak.
 Blocking 1: sweep.py:23 computes lift on the FULL labelled base (465, 0.4065) while validate.evaluate uses the RANKABLE base (399, 0.4160); adjacent tables in the log show lift 1.5992 and 1.5623 for the identical precision 0.650.
 Blocking 2: validation-log Verdict splices evaluate's "gap only" (sort by gap_score, 0.75-0.80, source of p=0.0005) with the sweep's weight_gap=1.0 (gap_score x suspect_bikes, 0.85) under one label. Same slip for staleness.
 Blocking 3: validate.py:118 sorts on gap_score alone, which saturates at 6, so the top-20 boundary falls inside a 15-way tie for 13 slots; precision is 0.85-0.90 depending on tie order, and sort_values defaults to non-stable quicksort.
 Ruling: fix all three plus the capacity-change test, the README contradiction, and a single-city guard on rank_stations, in ONE fix wave. Do NOT act on design questions (a) not_renting separation and (b) ordering by absolute gap / dropping suspect_bikes / raising GAP_SATURATION — those change what the product does, not whether it is correct, and are the user's call. Cost if wrong: the user overrules and we change the ordering later, which is a small edit to one function.
 IMPORTANT SCIENTIFIC FINDING from the review: staleness is inert for a reason the log misstates. alpha=5.0 hours of prior against a median 0.47 h of per-station-hour exposure means estimated rates span only 4.68-9.51 around a global 5.63 (std 0.55), so the demand term is effectively constant and staleness degenerates to a monotone function of idle time carrying no demand information. The log blames short spells; the prior swamping the data is the larger cause, and it means the sweep's monotonicity is partly structural.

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
