# Validation log

Detector: `velib.detect.rank_stations` (dock gap blended with Kaspi staleness,
`weight_gap=0.5`). Scored against Lyon's `disabled_bikes` field, which Lyon
publishes and Vélib' does not — `velib/validate.py` is the only module allowed
to read it. Evaluation code: `velib.validate.evaluate`.

## 2026-09-29, ~13:00–13:57 UTC (about 1 hour of data, 22 polls, first reading)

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
