# Validation log

Detector: `velib.detect.rank_stations` (dock gap blended with Kaspi staleness,
`weight_gap=0.5`). Scored against Lyon's `disabled_bikes` field, which Lyon
publishes and Vélib' does not — `velib/validate.py` is the only module allowed
to read it. Evaluation code: `velib.validate.evaluate`.

## Correction (2026-09-29): random baseline was scored on the wrong population

The entry below (first run) computed `baseline_random` against every labelled
station, but `rank_stations` drops stations below `min_bikes` before the
ranked methods ever see them. Random was therefore drawing from 465 stations
while the ranked methods competed over only 408–405 of them, and the excluded
stations had a measurably different disabled rate than the rankable ones —
handing random an easier or harder pool than every other method and inflating
`lift_over_random` across the board. `velib/validate.py` now restricts the
random baseline to the same rankable population the ranked methods use
(`combined["station_id"]`), and `label_stations` now also excludes stations
with a null `disabled_bikes` reading (unknown, not "zero" — relevant on
Vélib', which publishes only nulls) rather than folding them into "no
disabled vehicle". The corrected run is recorded below the original; the
original entry is kept for the record but its `random` and `lift_over_random`
values were computed on a biased baseline and should not be used.

## 2026-09-29, ~13:00–13:57 UTC (about 1 hour of data, 22 polls, first reading — superseded, see correction above)

The poller had been running roughly one hour at the time of this run. This is a
first reading on thin data, not a verdict — re-run as data accumulates.

```
Lyon rows 10230 | polls 22 | span 2026-09-29 13:00:11.606802+00:00 -> 2026-09-29 13:57:25.994593+00:00
base rate: 40.9% of 465 stations have a disabled vehicle

        method  precision_at_k  lift_over_random
      combined           0.600             1.475
      gap only           0.800             1.967
staleness only           0.250             0.615
        random           0.407             1.000
```

k=20. `random` is `baseline_random` (200 trials), not a single draw.

### Reading

Base rate is 40.9% of 465 Lyon stations — close to the ~45% referenced in the
brief, so a naive top-20 pick already scores around 0.4. That is the bar every
number above has to clear.

- **combined lift over random: 1.475.** By the thresholds fixed in advance
  (below 1.2 = not working, 1.2–1.5 = promising but unproven, above 1.5 with
  combined beating both single signals = pitch stands), this falls in the
  **1.2–1.5 band: promising but unproven.** It does not clear the bar for "the
  pitch stands."
- **combined does not beat gap-only.** Gap-only alone scores 0.800
  (lift 1.967), clearly ahead of combined's 0.600. This fails the second
  condition for the pitch to stand ("combined beating both single signals")
  even setting aside the lift threshold. On this hour of data the dock-gap
  signal alone is doing essentially all of the work, and blending in
  staleness is *diluting* the ranking, not sharpening it.
- **staleness-only is at or below random** (0.250 precision, lift 0.615, i.e.
  worse than chance). With about an hour of data and only ~21 polls per
  station, idle spells are almost all short and station demand-rate estimates
  are backed by very little exposure, so the staleness signal is likely still
  mostly noise at this stage rather than a settled result.

### Honest read

On this first hour, the detector as currently blended (`weight_gap=0.5`) has
not demonstrated that it beats a strong single signal: dock gap alone
outperforms it. The combined lift (1.475) sits just under the 1.5 pitch-stands
bar, and the requirement that combined beat both single signals is not met.
This is closer to "promising but unproven" than to a negative result — gap-only
clearing 1.97x lift shows there is real signal in the feed — but it is also not
a demonstrated win for combining the two signals as currently weighted, which
is what the pitch specifically claims. No parameters, weights, or thresholds
were changed after seeing this result. The right next step is more data (more
polls, more hours, ideally spanning multiple times of day) before drawing any
conclusion about the combined ranking or the weighting between signals.

## 2026-09-29, ~13:00–14:05 UTC (about 1h5m of data, 26 polls — corrected baseline)

Re-run after fixing the random-baseline population mismatch and the
null-vs-zero labelling bug described in the correction above. Same
`weight_gap=0.5` detector, no parameters changed. More data had accumulated
between the first run and this one (22 → 26 polls) simply because time had
passed; the fix itself did not add data.

```
Lyon rows 12090 | polls 26 | span 2026-09-29 13:00:11.606802+00:00 -> 2026-09-29 14:05:26.014245+00:00
labelled population: 465 stations, disabled rate 0.402
rankable population: 405 stations, disabled rate 0.415
excluded (below min_bikes): 60 stations, disabled rate 0.317

        method  precision_at_k  lift_over_random
      combined           0.700             1.736
      gap only           0.800             1.984
staleness only           0.250             0.620
        random           0.403             1.000
```

k=20. `random` is `baseline_random` (200 trials) computed on the 405-station
rankable population, not the full 465-station labelled population — this is
the corrected number; see the correction note above for why the two differ.
The excluded (sub-`min_bikes`) stations have a noticeably lower disabled rate
(0.317) than the rankable population (0.415), confirming the original bug
would have understated the base rate and inflated every lift.

### Reading

- **combined lift over random: 1.736.** This now clears the 1.5 threshold for
  "the pitch stands" on the lift criterion alone — a clear move up from the
  1.475 measured with the biased baseline (partly the fix, partly ~10 more
  minutes of data).
- **combined still does not beat gap-only.** Gap-only alone scores 0.800
  (lift 1.984), still ahead of combined's 0.700. The second condition for
  "the pitch stands" — combined beating *both* single signals — is still not
  met, even though the lift threshold now is. Dock gap alone remains the
  strongest single ranking on this data; the 50/50 blend continues to trail
  it rather than improve on it.
- **staleness-only is still below random** (0.250 precision, lift 0.620).
  Consistent with the first run — with about an hour of data, per-station
  demand-rate estimates still rest on very little exposure.

### Honest read

The corrected baseline moves the combined lift across the 1.5 line, but the
"pitch stands" verdict requires clearing *both* conditions together, and
combined has not beaten gap-only in either run. The most defensible reading
right now: the dock-gap signal carries real, demonstrated lift (up to ~2x
random) on live Lyon data, but blending it 50/50 with staleness has not yet
been shown to help — on this data it hurts, by a full 10 points of precision.
That is itself a useful, honest finding, not a reason to retune `weight_gap`
here (that would be fitting the test set after seeing the number). No
parameters were changed to produce this table; only the baseline population
and the null-handling bug were fixed. The right next step is the same as
before — accumulate more hours of data, across more of the day, before
concluding anything about the combined weighting.
