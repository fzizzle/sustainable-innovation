# Validation log

Detector: `velib.detect.rank_stations` (dock gap blended with Kaspi staleness,
`weight_gap=0.5`). Scored against Lyon's `disabled_bikes` field, which Lyon
publishes and Vélib' does not — `velib/validate.py` is the only module allowed
to read it. Evaluation code: `velib.validate.evaluate`.

**A note on stability, read before any number below:** at `k=20`, one station
is 5 percentage points of precision@20, and the Lyon dataset gains a poll
every 2 minutes, so the ranking each method produces can shift by a handful
of stations between two runs minutes apart. Across the three runs in this
log — spanning roughly one hour of total data collection — `combined`'s
precision@20 moved from 0.600 to 0.700 to 0.750, and `gap only` from 0.800 to
0.800 to 0.750, purely from more data accumulating and small changes in which
stations cross the ranking boundary, not from any code or parameter change.
Nothing here should be read as a stable measurement yet. Each entry below is
a snapshot at a point in time, not a verdict — a real conclusion needs many
more hours of data, ideally spanning different times of day, before the
numbers stop moving by tenths between re-runs.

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

## Correction (2026-09-29): random baseline was simulated when it has an exact closed form

`baseline_random` estimated `E[precision@k]` by Monte Carlo (200 trials by
default). But drawing k stations without replacement from a population where
a share p is faulty has expected precision exactly p, by linearity of
expectation — each draw is marginally a hit with probability p, independent
of k or population size. There is nothing to simulate, and the simulation
noise (measured up to ~1% error on live Lyon data at the default trial count)
was landing in the denominator of every reported lift. `baseline_random` now
returns the population's `has_disabled` mean directly; `seed` and `trials`
are accepted and ignored so no caller needed to change. The run below uses
the analytic baseline.

## 2026-09-29, ~13:00–14:07 UTC (about 1h7m of data, 27 polls — analytic baseline, final for this session)

Same `weight_gap=0.5` detector, no parameters changed. ~2 more minutes of
data accumulated since the previous entry purely from elapsed time.

```
Lyon rows 12555 | polls 27 | span 2026-09-29 13:00:11.606802+00:00 -> 2026-09-29 14:07:26.019769+00:00
labelled population: 465 stations, disabled rate 0.3978
rankable population: 406 stations, disabled rate 0.4163

        method  precision_at_k  lift_over_random
      combined          0.7500            1.8018
      gap only          0.7500            1.8018
staleness only          0.2500            0.6006
        random          0.4163            1.0000
```

k=20. `random` is now the exact population rate of the 406-station rankable
population (0.4163), not a simulated estimate.

### Reading

- **combined and gap-only have converged to the same precision@20 (0.750,
  lift 1.802).** This is consistent with the stability note at the top of
  this log, not evidence that the two methods are now equivalent: at k=20 a
  single station crossing the ranking boundary as the dataset grows by two
  more polls is enough to move either score by 0.05. Across the three runs
  logged here, combined has moved 0.600 → 0.700 → 0.750 and gap-only has
  moved 0.800 → 0.800 → 0.750 — they met in the middle, they did not
  necessarily become the same detector.
- **Both now clear the 1.5 "pitch stands" lift threshold**, and for the first
  time in this log combined is not behind gap-only. On a single reading this
  looks like the pitch standing, but given the swings above, one run is not
  enough to call it — this needs to hold up over several more hours and
  several more snapshots before it is a claim rather than a data point.
- **staleness-only remains below random** (0.250 precision, lift 0.601),
  consistent across all three runs.

### Honest read

This is the most favourable reading so far, and it may simply reflect one
more poll's worth of data moving the ranking rather than a real, stable
result. Given the instability documented at the top of this log, no
conclusion should be drawn from this single run — the right next step
remains the same: keep the poller running, re-run `validate.evaluate`
after several more hours (ideally spanning different times of day), and
look for the numbers to settle rather than continue swinging by tenths
before treating any threshold crossing as a verdict. No parameters were
retuned to produce this table; only the two bugs described in the
correction notes above were fixed.

## 2026-09-29, ~13:00–14:13 UTC (about 1h13m of data, 30 polls — blend weight sweep)

`velib.sweep.sweep_weights` added. This run sweeps `weight_gap` over
`(0.0, 0.1, 0.25, 0.4, 0.5, 0.6, 0.75, 0.9, 1.0)` at `k=20` on the same Lyon
data, and adds a binomial significance test beside each precision@20 so a
20-station sample is not over-read.

```
data: 13950 rows, 30 polls, 1.22 hours
window: 2026-09-29 13:00:11.606802+00:00 -> 2026-09-29 14:13:37.039742+00:00
labelled population: 465 stations, base rate 0.4065
rankable population: 399 stations, base rate 0.4160
```

### precision@20, with significance

`P(X >= hits)` is the binomial tail under the rankable base rate
(p = 0.4160, n = k = 20) — the chance a method with no real signal would
score at least this well by luck, computed with `math.comb` (no `scipy`
available).

```
        method  precision_at_k  lift_over_random  hits/20  P(X>=hits)
      combined           0.650            1.5623       13      0.0298
      gap only           0.800            1.9229       16      0.0005
staleness only           0.200            0.4807        4      0.9889
```

Gap-only's 16/20 is far outside chance (p < 0.001). Combined's 13/20 is
significant at p = 0.03 but far weaker. Staleness-only's 4/20 sits at
p = 0.99 — indistinguishable from, or worse than, a coin flip; it has not
demonstrated any signal on this data.

### blend weight sweep

```
 weight_gap  precision_at_k  lift_over_random
       0.00            0.40            0.9841
       0.10            0.45            1.1071
       0.25            0.50            1.2302
       0.40            0.60            1.4762
       0.50            0.65            1.5992
       0.60            0.80            1.9683
       0.75            0.80            1.9683
       0.90            0.85            2.0913
       1.00            0.85            2.0913
```

**Denominator note:** the `lift_over_random` column in the table above was
computed by `sweep_weights` against the 465-station labelled population's
base rate (0.4065), not the 399-station rankable population's base rate
(0.4160) that the significance table above uses and that `evaluate` uses
everywhere else in this log. That mismatch is why `weight_gap = 0.50`'s lift
here (1.5992) does not match `combined`'s lift in the significance table
above (1.5623) even though both rows report the identical 0.650 precision —
two measurements of the same ranking should not print two different lifts.
`sweep_weights` has been fixed to read both `precision_at_k` and
`lift_over_random` straight off `validate.evaluate`'s own table, so it always
uses the same rankable-population denominator as everything else. The table
above is left as originally recorded (its precision column is correct and
unaffected); a fresh run under the fixed code would show `weight_gap = 0.50`
at lift 1.5623, matching `combined` above, and every other lift value in the
table would shift to match its rankable-population equivalent too.

### Reading the shape, not the peak

The curve is **monotonically rising toward `weight_gap = 1.0`**, not peaked in
the middle. `weight_gap = 0.00` sits at chance (lift 0.98); every step toward
pure gap weighting increases precision, and the maximum sits at the pure-gap
end, `weight_gap = 1.00` (precision 0.85). **These are not the same rankings
as the `staleness only` / `gap only` rows in the significance table above,
and the two pairs of numbers should not be read as re-measurements of each
other:**

- `weight_gap = 0.00` ranks by `score = staleness × suspect_bikes` (weight_gap
  only zeroes out the gap term in the blend; the multiplication by
  `suspect_bikes` still happens). `staleness only` above ranks by raw
  `staleness` alone. That is why they show different numbers (0.40 here vs.
  0.20 there) on the same data — two different rankings, not a discrepancy.
- `weight_gap = 1.00` ranks by `score = gap_score × suspect_bikes`. `gap only`
  above ranks by raw `gap_score` alone (with `gap` as a tie-break, since
  `gap_score` saturates and produces large tie blocks — see the tie-break fix
  noted below). That is why 0.85 here and 0.75–0.80 there are both real,
  correctly-computed numbers for two different methods, not two conflicting
  measurements of "gap-only precision."

A middle peak would say the two signals catch different broken bikes and
combining them helps; a monotonic rise says they do not — on this data the gap
is doing all of the work, and staleness only dilutes it. This matches the
significance test above: the `gap only` ranking is the one with strong,
unambiguous significance.

**Tie-break note:** `gap only`'s ranking (`validate.rank_by_gap`) now sorts by
`gap_score` with `gap` as an explicit tie-break, using a stable sort, rather
than sorting on `gap_score` alone with pandas' default (unstable) quicksort.
`gap_score` saturates at `GAP_SATURATION = 6`, and on this data the top-20
boundary can fall inside a block of stations tied on gap_score, so the old
sort's precision@20 depended on tie order — itself a function of row order
in the input, not of any station's actual gap — and did not reliably
reproduce across runs on the same data. The `gap only` figures already
recorded in this log were produced before this fix and have not been
re-run against live data to confirm they are unchanged; treat them as
possibly tie-order-dependent until the next live run recomputes them under
the fixed, stable sort.

This shape has now shown up consistently across every run in this log
(gap-only >= combined >= staleness-only, gap-only always closest to or above
the 1.5–2x band, staleness-only always at or below random). It should still
be treated as a single ~1.2-hour window on one city, per the stability note
at the top of this log — but "shift `weight_gap` toward 1.0" is a
data-driven statement here, not a retune to make the curve look better: the
weight was never adjusted to produce this result, only read off after the
fact.

## Verdict

Judged against the thresholds fixed in Task 6 Step 5 (lift < 1.2 = not
working; 1.2–1.5 = promising but unproven; > 1.5 with combined beating both
single signals = pitch stands):

- **The dock gap alone works.** `evaluate`'s `gap only` ranking — sorted
  purely by `gap_score` (with `gap` as a tie-break) — has scored
  precision@20 0.75–0.80 across every reading in this log, lift 1.8–2.0x
  random, p <= 0.0005 on a binomial test each time; that p-value is
  specifically the significance of this ranking. The sweep's
  `weight_gap = 1.0` row reaches a higher 0.85 (lift 2.09) on the same data,
  but that is a *different* ranking — `score = gap_score × suspect_bikes`,
  not raw `gap_score` — so the two numbers should be read as two related but
  distinct results, not two measurements of "gap-only precision." Both show
  the dock gap carrying real, repeated signal.
- **The 50/50 blend does not clear the bar.** Combined's lift has moved
  1.48 → 1.74 → 1.80 → 1.56 across runs — mostly in the "promising but
  unproven" to "pitch stands on lift alone" range — but it has never beaten
  gap-only, which the pitch requires. On this run combined is significant
  (p = 0.03) but markedly weaker than gap-only (p = 0.0005), and the sweep
  shows precision rising monotonically as weight moves away from the blend
  and toward pure gap. **The finding is not that blending helps; it is that
  the dock gap's ~2x over-count of real disabled equipment (noted in
  `detect.py`) is, on its own, a usable triage signal, and mixing in
  staleness at 50/50 dilutes rather than sharpens it.**
- **Staleness is untested, not disproven.** It has scored at or below chance
  in every run (0.20–0.25 precision, p >= 0.96), but the window so far is
  about 1.2 hours: an idle spell observed in this data can be at most an
  hour long, and every per-station-hour demand rate that `staleness_score`
  depends on rests on a single hour of observations. The signal has not yet
  had the conditions — multi-hour idle spells, demand rates estimated across
  several hours or days — that its own design requires to say anything. A
  fair test needs data spanning many hours, ideally multiple times of day,
  before staleness can be called either working or not.

  **Correction, not a replacement, to the explanation above:** short idle
  spells are a real contributing cause, but they are not the larger one. The
  larger cause is that `demand.estimate_rates`'s Gamma-Poisson prior swamps
  the data at this data volume: `alpha = 5.0` hours of prior exposure is
  being weighed against a **median of only 0.47 hours** of actual
  per-station-hour exposure on this window, so almost every station-hour's
  posterior rate is dominated by the network mean rather than by what that
  station actually did. Measured on this data, the resulting per-station
  rates span only 4.68–9.51 rentals/hour around a global mean of 5.63
  (std 0.55) — a narrow band that makes the demand term of `staleness_score`
  effectively constant across stations. With the demand term nearly
  constant, `staleness` collapses to a monotone function of idle time alone
  and carries essentially no per-station demand information — which also
  means the sweep's monotonic rise toward the gap (see "Reading the shape,
  not the peak" above) is **partly structural, not purely empirical**: with
  the demand term flattened, staleness could not have distinguished stations
  even if the underlying signal were real. The concrete implication:
  staleness has not had a fair test yet, and giving it one needs a much
  smaller `alpha` (or, better, many more hours of data so `alpha = 5.0`
  stops dominating) before its precision numbers mean anything either way.
- **What this rests on:** all of the above is ~1.2 hours of live Lyon data
  (30 polls, 13,950 rows), one snapshot in a series that has already moved by
  tenths of precision@20 between reruns minutes apart (see the stability note
  at the top of this log). Treat every number here as a point-in-time
  reading, not a settled measurement.
- **The MFP claim, stated honestly:** the dock-gap signal is a validated,
  significant triage aid for Lyon-style feeds that publish `disabled_bikes`
  (and, by extension, plausibly for Vélib', which cannot be validated the
  same way but shares the same dock-gap definition). The Kaspi staleness
  signal and the two-signal blend are not yet demonstrated to add value over
  the gap alone; the honest conclusion at this point in the project is
  "one signal works, the second is unproven, and combining them as
  currently weighted has not helped" — not "the two-signal detector works."
  No weight, threshold, or parameter was adjusted after seeing these numbers
  in order to make this look better.

## 2026-11-03: rolling backtest over 1–4 Oct 2026 (supersedes the readings above as the headline)

`velib.backtest.rolling_backtest` replays `validate.evaluate` at 12 cut-offs,
6 h apart, from 12 h after the first poll to the last one. At each cut-off the
snapshots, inferred events and rates use only data at or before it, and the
labels are each station's latest reading as of the cut-off. Data: Lyon
snapshots 2026-10-01 10:00 to 2026-10-04 19:10 UTC, 4,853 polls, 465
stations. Same detector, `weight_gap=0.5`, `k=20`.

```
$ python3 -m velib.backtest
                          cutoff  combined  gap only  staleness only  random
2026-10-01 22:00:43.567769+00:00      0.80      0.90            0.00   0.329
2026-10-02 04:00:43.567769+00:00      0.60      0.95            0.10   0.275
2026-10-02 10:00:43.567769+00:00      0.50      0.75            0.05   0.289
2026-10-02 16:00:43.567769+00:00      1.00      1.00            0.30   0.664
2026-10-02 22:00:43.567769+00:00      0.75      1.00            0.35   0.490
2026-10-03 04:00:43.567769+00:00      0.60      0.90            0.10   0.359
2026-10-03 10:00:43.567769+00:00      0.55      0.85            0.15   0.339
2026-10-03 16:00:43.567769+00:00      0.80      1.00            0.30   0.541
2026-10-03 22:00:43.567769+00:00      0.70      0.95            0.25   0.390
2026-10-04 04:00:43.567769+00:00      0.55      0.85            0.10   0.341
2026-10-04 10:00:43.567769+00:00      0.65      0.90            0.35   0.345
2026-10-04 16:00:43.567769+00:00      0.80      0.95            0.25   0.544

                 mean precision@20   mean lift per cut-off
combined              0.692               1.743
gap only              0.917               2.373
staleness only        0.192               0.449
random                0.409               1.000
```

With `--alpha 0.5` (a prior ten times weaker): combined 0.712 (lift 1.786),
gap only 0.921 (2.386), staleness only 0.288 (0.694).

### Reading

- **The dock gap alone works, at every cut-off.** It beat random at all 12
  and was never below the blend (tied once, at 16:00 on 2 Oct). Its worst
  cut-off was 0.75 against a random 0.29.
- **The blend does not clear the bar.** Its mean lift (1.74) passes 1.5, but
  it never beats the gap alone, which the "pitch stands" verdict requires.
- **Staleness is below random, and not only because of the prior.** The
  earlier verdict blamed `alpha = 5.0` swamping thin data. With four days of
  data and with `alpha = 0.5`, staleness still scores below chance (lift
  0.45 and 0.69). alpha 0.5 was run to test that explanation, not to tune:
  no parameter was changed on the strength of it.
- **The base rate moves with the time of day,** from 0.28 at 04:00 to 0.66
  at 16:00, so a single precision figure means little without its random.

### Caveats

The 12 cut-offs are not independent trials: a bike that stays broken counts
at several. Lyon only; Paris still cannot be validated. The dock gap shares
part of its arithmetic with Lyon's label, so on Lyon it is partly a
reconstruction of what it is scored against (see the build log: the identity
holds for 63% of stations).

### Consequence

On this evidence the app now defaults to the dock gap alone
(`weight_gap = 1.0` on the Broken bikes and Live map pages). The slider
remains, and `detect.DEFAULT_WEIGHT_GAP` stays 0.5 so the `combined` rows in
this log keep measuring the same thing.

## 2026-11-03: Task 8: the round's order, and out-of-service stations

Two design questions left open by the final branch review (build log, 29 Sep):
(a) should not-renting stations be demoted or separated, and (b) should the
round be ordered by absolute gap, gap share or gap × exposure?

**Method.** Candidate orderings at `weight_gap = 1.0`, scored at 24 cut-offs 3 h
apart on Lyon. The choice was made on the 1–2 Oct cut-offs and confirmed on
3–4 Oct; no candidate was added or changed after looking at the 3–4 Oct
figures. Besides precision@20, each round is scored on *units*: the disabled
bikes it reaches (sum of `disabled_bikes` over its 20 stations).

```
                                   1-2 Oct (choose)   3-4 Oct (confirm)
order                               prec    units      prec    units
gap_score x suspect_bikes (old)     0.889   48.8       0.903   52.4
absolute gap                        0.900   55.2       0.923   59.1
gap share of capacity               0.861   47.7       0.870   51.7
gap^2 / capacity                    0.900   54.0       0.903   57.3
gap_score (saturating at 12) x sb   0.889   49.9       0.903   52.7
random                              0.414   13.8       0.410   13.3
```

Ordering by absolute gap reaches about 13% more disabled bikes per round on
both halves, at equal or better precision. The old score multiplied by
`suspect_bikes`, so a full station with a small gap outranked a drained one
with a large gap (Paris, at the last poll: André Mazet, 50 bikes and a 4-dock
gap, ranked 2nd, above Saint-Placide, 3 bikes and a 23-dock gap).

Not-renting stations among the rankable ones held a disabled bike at a rate of
0.08 (1–2 Oct) and 0.18 (3–4 Oct), against about 0.41 overall. Taking them off
the round changed precision by at most 0.006.

**Change.** `detect.rank_stations` now scores

    score = weight_gap * max(gap, 0) + (1 - weight_gap) * staleness * suspect_bikes

which is the absolute gap at the default `weight_gap = 1`, and sorts renting
stations before not-renting ones. The Broken bikes page lists not-renting
stations apart from the round, and the field walk keeps the ranking's order.

**Effect on the logged series.** `combined` (`weight_gap = 0.5`) now measures a
different score, and `gap only` re-sorts it, so its ties fall differently.
`python3 -m velib.backtest` after the change:

```
                 mean precision@20   mean lift per cut-off
combined              0.567               1.423
gap only              0.904               2.334
staleness only        0.192               0.449
random                0.409               1.000
```

The new blend is weaker than the old one (0.692) because its two terms are
now on their natural scales: `staleness × suspect_bikes` runs to tens of bikes
where the gap is usually a handful of docks, so at `weight_gap = 0.5` staleness
dominates. The slider is a weight between two counts, not a 50/50 mix. The
default, the gap alone, is unaffected: precision 0.911 and 0.920 on the two
halves at 3-hourly cut-offs, as in the table above.

## 2026-11-22: score the round as dispatched

### Review findings addressed

Tasks 1, 4 and 5 of the 2026-11-22 review-fixes plan corrected three gaps between
what the detector page described and what the code and backtest measured:

- **Task 1 (threshold persistence, dark stations and stable ties):**
  `detect.gap_persistence` previously counted any trailing poll with `gap >= 1`
  rather than holding the stated threshold (`min_docks = 5`), and bridged
  collection breaks longer than 5 minutes. `detect.gap_runs` now requires
  `gap >= min_docks` on every poll of the run and restarts after any break
  longer than `config.MAX_POLL_MINUTES` (5 min). `detect.rank_stations` marks
  stations with `bikes == 0`, `docks_free == 0` and `capacity > 0` as
  `dark` and breaks score ties stably by ascending `station_id` rather than
  snapshot row order. `detect.dispatch_round` and `detect.round_candidates` now
  supply one shared round definition to the detector page, the backtest and the
  field walk.
- **Task 4 (validation baselines):** `validate.evaluate`'s `gap only` row now
  calls `detect.rank_stations(..., weight_gap=1.0)` directly (`rank_by_gap` is
  removed), so `backtest_cutoffs.parquet` and `backtest_orderings.parquet`
  measure the exact same ranking. `staleness only` and the alternative
  orderings in `backtest._by` now put renting stations ahead of closed
  (`not_renting`) stations with stable `station_id` tie-breaking, and
  `baseline_random` is computed over the labelled renting rankable population
  rather than including closed stations.
- **Task 5 (scoring the dispatched round):** Previous backtests scored only the
  top 20 stations by dock gap, not the variable-size round the app actually
  dispatches (`>=5` unaccounted docks held for 3 polls, `min_bikes = 0`,
  renting and not dark). `backtest.score_dispatch` now scores that round at the
  same 24 3-hourly Lyon cut-offs (2026-10-01 22:00 to 2026-10-04 19:00 UTC) and
  writes `data/backtest_dispatch.parquet`.

### The dark-station rule

Inspecting the dispatched round on the shipped 1–4 Oct Lyon data before the fix
showed 27 flags where a renting station reported zero bikes and zero free docks
(1.1 per check); **0 of 27 (0.0%, 0.00× random)** held a disabled bike. By
contrast, zero-bike stations that still reported free docks held a disabled
bike in 36 of 42 flags.

A station with `bikes == 0`, `docks_free == 0` and `capacity > 0` is
now marked `dark`: it is never flagged for the mechanic's round and is listed
beside `not_renting` stations as an outage for the operator. Zero-bike stations
with free docks remain eligible for the round. On Paris at the same 24 checks,
0 dark flags appear.

**Provisional status (awaits A2):** the dark-station rule was chosen after
looking at 1–4 Oct Lyon data. It is not yet an out-of-sample finding and must be
confirmed on held-out days collected in A2 of the 2026-11-05 improvement plan.

### Before and after (`python -m velib.backtest --save`, 24 Lyon checks, 3-hourly)

#### Dispatched round (`backtest_dispatch.parquet`)

"Before" is the pre-fix measurement from the 2026-11-22 review spec (old
`>=1`-dock persistence, before `score_dispatch` existed so pooled lift was not
yet computed). "After" is the regenerated `data/backtest_dispatch.parquet`.

| Variant | Pooled share | Pooled lift | Mean per check (`flagged > 0`) | Mean lift per check | Flagged / check | Units / round | Dark / check |
|---|---|---|---|---|---|---|---|
| Before: dispatched with dark (`>=1` persist) | 84.2% | — | 73.9% | — | 11.9 | — | 1.1 (included) |
| Before: without dark (`>=1` persist) | 93.0% | — | 85.6% | — | 10.8 | — | 1.1 (excluded) |
| **After: shipped round (`>=5` persist, not dark)** | **92.6%** (212/229) | **1.80×** | **85.5%** (24/24 > random) | **2.16×** | **9.5** | **38.6** | **1.1** (27 total) |

Requiring `gap >= 5` on all 3 consecutive polls (and restarting on >5-minute
collection breaks) drops mean round size from 10.8 to 9.5 stations while
keeping pooled share at 92.6% (1.80× random) and mean per check at 85.5% (2.16×
random). Pooled lift (1.80×) is lower than mean lift per check (2.16×) because
rounds grow to 32–42 stations during late-afternoon and evening peaks (18:00 and
21:00 Paris time) when Lyon's random base rate is 0.65–0.70 (weighted random base
rate 51.3% vs unweighted 40.8%).

#### Top-20 methods benchmark (`backtest_cutoffs.parquet`, `k=20`)

| Method | Before prec@20 | Before lift | After prec@20 | After lift | After worst | After > random |
|---|---|---|---|---|---|---|
| `gap only` | 90.8% | 2.33× | 90.8% | 2.33× | 60% | 24 / 24 |
| `combined` (`weight_gap = 0.5`) | 56.5% | 1.39× | 56.5% | 1.39× | 25% | 22 / 24 |
| `staleness only` | 19.6% | 0.47× | 17.9% | 0.42× | 0% | 0 / 24 |
| `random` | 41.2% | 1.00× | 41.1% | 1.00× | 27% | — |

#### Round orderings (`backtest_orderings.parquet`, `k=20`, `weight_gap = 1.0`)

| Ordering | Before prec@20 | Before lift | Before units | After prec@20 | After lift | After units |
|---|---|---|---|---|---|---|
| Unaccounted docks (current) | 91.7% | 2.36× | 58.1 | 90.8% | 2.33× | 57.3 |
| Gap score × bikes at risk (previous) | 89.8% | 2.30× | 51.3 | 89.0% | 2.28× | 50.6 |
| Share of capacity | 86.3% | 2.20× | 50.0 | 86.0% | 2.20× | 49.6 |

`gap only` in `cutoffs` and `Unaccounted docks (current)` in `orderings` now
agree exactly at 90.8% (2.33× random); the −0.8 pp shift in `orderings` from
91.7% comes from deterministic ascending `station_id` tie-breaking in
`rank_stations`. Ordering by unaccounted docks still reaches 13.2% more
disabled bikes per round than the previous score (57.3 vs 50.6).

## 2026-11-23: bounce-back signal, pre-registered

Written and committed before any labelled run of the bounce-back scorer
(`velib.backtest.score_bounce`, `python3 -m velib.backtest --bounce`). The plan
is `docs/superpowers/plans/2026-11-23-bounce-back-signal.md`.

**Signal.** A rental of one bike type, then only quiet polls, then a return of
the same type at the same station within W minutes (Kaspi, Raviv & Tzur 2016,
§5.3). Each station is scored against a coincidence null built from its own
shrunk return rate, scaled so the network's excess is zero
(`velib.bounce.bounce_scores`). A label-free count over 1–4 Oct found no
network-wide excess (6,087 two-minute pairs against about 7,700 expected by
chance), so any signal has to be a per-station excess.

**What is scored.** At each 3-hour cut-off, the top 20 stations by bounce
p-value among round candidates that are *not* on the dispatched round and have
at least one bounce. Two proxies are scored, because Lyon's label only covers
bikes the operator already knows are broken:
1. *Off-round:* the share holding a disabled bike, against random over the
   labelled off-round candidates.
2. *Rise:* the share whose `disabled_bikes` rises within 6 hours, against the
   rising share of off-round candidates. A cut-off whose 6 hours run past the
   data is left out.

**Choose half.** Cut-offs from 1 Oct 22:00 to 2 Oct 23:59 UTC. Grid: W ∈ {2, 3,
5} min × look-back ∈ {6 h, 24 h}. Pick the highest pooled off-round lift
(pooled hits ÷ pooled stations, divided by mean random). On a tie, take the
smaller W, then the shorter look-back.

**Confirm half.** The chosen configuration, run once, on cut-offs from 3 Oct
00:00 to 4 Oct 19:10 UTC. No re-runs with other settings afterwards.

**GO** only if, on the confirm half, either:
- (a) the pooled off-round lift is ≥ 1.25 **and** precision beats random at
  ≥ 2/3 of the cut-offs, **or**
- (b) the pooled rise lift is ≥ 1.5.

Otherwise **NO-GO**. The result is logged below either way. A GO adds the
signal as context only (a station-panel card and a watch list). It does not
change the dispatch rule until a held-out check (plan A2) passes.

## 2026-11-23: bounce-back signal, NO-GO on 3–4 Oct

The pre-registered test above, run once per configuration on the choose half
and once on the confirm half. `k = 20`, 3-hour cut-offs, Lyon.

**Choose half (1 Oct 22:00 – 2 Oct 23:59 UTC, 9 cut-offs).**

| W | Look-back | Off-round hits | Precision | Random | Lift | Ahead of random | Rise lift |
|---|---|---|---|---|---|---|---|
| 2 min | 6 h | 88/180 | 0.489 | 0.399 | 1.23 | 7 / 9 | 1.08 |
| 2 min | 24 h | 84/180 | 0.467 | 0.399 | 1.17 | 7 / 9 | 1.05 |
| **3 min** | **24 h** | **97/180** | **0.539** | **0.399** | **1.35** | **9 / 9** | 1.02 |
| 3 min | 6 h | 88/180 | 0.489 | 0.399 | 1.23 | 7 / 9 | 1.11 |
| 5 min | 6 h | 86/180 | 0.478 | 0.399 | 1.20 | 6 / 9 | 1.10 |
| 5 min | 24 h | 90/180 | 0.500 | 0.399 | 1.25 | 7 / 9 | 0.94 |

Chosen: W = 3 min, 24 h look-back.

**Confirm half (3 Oct 00:00 – 4 Oct 19:10 UTC, 15 cut-offs), run once.**

| Measure | Result | GO needs |
|---|---|---|
| Pooled off-round precision | 137/300 = 0.457, against random 0.396 | — |
| Pooled off-round lift | **1.15** | ≥ 1.25 |
| Ahead of random | 12 / 15 cut-offs | ≥ 10 / 15 |
| Pooled rise lift | 93/260 = 0.358, against 0.425 → **0.84** | ≥ 1.5 |

**Verdict: NO-GO.** Rule (a) fails on lift and rule (b) fails outright.
Bounce-backs stay out of the app.

What it means:
- Off the round, stations that bounce more than chance hold a disabled bike a
  little more often than random (about 1.15–1.35×). The edge is too small to
  send anyone, and it shrank from the choose half to the confirm half.
- A bounce excess does not predict that a station's disabled count rises in
  the next 6 hours. It scored below random.
- Hits are nearly flat across cut-offs (often 9 of 20). With a 24-hour
  look-back the same stations stay on top for many cut-offs, so the 15
  confirm cut-offs are far from 15 independent checks.
- The test cannot see the case bounce-back was meant for (a broken bike the
  feed still counts as available). Lyon cannot label it. It stays open for
  the blind field walk, but there is no backtest case for it.

## Correction (2026-11-23): the bounce window was one poll short

The final branch review found that `bounce_pairs` compared the time between
polls with the window exactly. Lyon's polls are 60.00008 s apart (median), so
two polls span slightly more than 2.0 minutes and the pair was dropped. Every
"W minutes" in the two entries above really meant W − 1 polls: the grid
{2, 3, 5} tested 1, 2 and 4 polls, and the chosen "3 min" was two polls, about
2 minutes. The label-free count was off by the same amount: there are 9,676
pairs within two polls, not 6,087. That is above the crude coincidence
estimate of about 7,700. At five polls, 13,846 pairs against about 18,000
remain below it. The crude estimate ignores the "nothing in between" rule, so
neither number shows a clear network-wide excess.

`bounce_pairs` now allows `WINDOW_SLACK_MIN = 0.25` minutes, so a window of W
minutes means W polls (`test_poll_jitter_does_not_shrink_the_window`). The
same grid, re-run with the fix:

| W (polls) | Choose lift, 6 h | Choose lift, 24 h | Confirm lift, 24 h | Confirm ahead | Confirm rise lift |
|---|---|---|---|---|---|
| **2** | 1.23 | **1.34** (9 / 9) | **1.14** | 12 / 15 | 0.84 |
| 3 | 1.14 | 1.20 | 1.18 | 11 / 15 | 0.87 |
| 5 | 1.17 | 1.14 | 1.12 | 10 / 15 | 0.91 |

The pre-registered rule picks two polls with a 24 h look-back, the same
setting the original run tested. It confirms at 1.14 (136/300 = 0.453 against
0.396). **The verdict is unchanged: NO-GO.** No window on the confirm half
reaches 1.25 or a rise lift of 1.5. The confirm rows for 3 and 5 polls are
shown only to prove that. They are not a second chance to pass.

A note on the rise proxy: the share of off-round stations whose disabled
count rises within 6 hours runs from about 0.10 at night to 0.87 at midday.
It mostly tracks the daily cycle, which makes it a weak test.

## 2026-11-23: staleness on a label that can see it (K4), pre-registered

Written and committed before any run of `velib.backtest.score_outage`. The
plan is `docs/superpowers/plans/2026-11-23-kaspi-implementation.md`, Task 4.

**Why a new label.** Staleness is Kaspi, Raviv & Tzur's §5.2 add-on: time
without a rental at a station that still has bikes. It fires only when nothing
at a station gets rented, so what it can detect is a station that has stopped
working, not one broken bike among working ones. Lyon's disabled count cannot
score that. The fair label is `validate.goes_out_of_service`: among stations
renting and not dark at the cut-off, those that stop renting or go dark within
the next hour.

**What is scored.** At each 3-hour cut-off from 1 Oct 22:00 UTC whose hour fits
in the data, the top 20 open stations by staleness, with the K2 rates
(`demand.kaspi_rates`: exposure only while ≥ 3 bikes, neighbour prior within
400 m). Random is the share of all labelled open stations that go out. The
shipped default rates are run beside it for comparison only; they do not
decide.

**Pass** if the pooled lift (pooled hits ÷ pooled picks ÷ mean random) is
≥ 1.5 **and** staleness beats random at ≥ 2/3 of cut-offs.

**Status of the result.** 1–4 Oct has already been used to choose and confirm
three times, so this is exploratory either way. A pass moves staleness toward
the station panel ("this station may have stopped renting") only after days
that A1 collects confirm it, with the same rule. A fail drops staleness from
the ranking for good, closing improvement-plan B2.

## 2026-11-23: staleness on the out-of-service label (K4), FAIL

The pre-registered test above, run once. `k = 20`, 23 cut-offs from 1 Oct 22:00
to 4 Oct 16:00 UTC (the last cut-offs are left out because their hour runs past
the data), Lyon.

| Rates | Hits | Precision | Random | Lift | Ahead of random | Pass needs |
|---|---|---|---|---|---|---|
| **K2 (≥ 3 bikes, neighbours)** | **4/460** | **0.009** | **0.008** | **1.06** | **3 / 23** | ≥ 1.5 and ≥ 16 / 23 |
| Shipped default (comparison only) | 4/460 | 0.009 | 0.008 | 1.06 | 3 / 23 | — |

**Verdict: FAIL.** Staleness does not pick out stations that are about to stop
renting. Under 1% of open Lyon stations go out of service in any given hour, so
the test is thin: 4 hits in 460 picks. Even so, the stalest stations go out at
about the rate of any open station, and at 20 of 23 cut-offs they did no better
than random. The K2 rates change which stations are stalest a little, not the
result.

**Consequence for B2.** Staleness has now failed on both labels: the per-bike
one (Lyon's disabled count, below random at every reading) and the one fitted
to what §5.2 really detects. By the pre-registered rule it leaves the ranking.
It stays in the code as a comparison baseline and as context in the station
panel. Removing the analyst-mode weight slider is a product change, left for
the project owner to decide.

## 2026-11-23: Kaspi signals on the blind walk (K1), pre-registered

Written before any walk that carries the new groups. The field check on the
validation page now adds two groups to the round and the random controls:
the top stations by staleness and by the floor signal (`velib/floor.py`, K3),
each taken *off* the round (default 5 each). The sheet still shows no scores
and no group names; the key records the groups. The walker now records, bike
by bike, `fault_type` (flat tyre, broken chain, saddle missing, saddle
reversed, dead battery, broken dock, other) and `shown_available` (did the app
count that bike as available). `fieldwork.score_walk` reports each group's hit
rate and lift over the controls, and counts the **blind spot**: broken bikes
the app still showed as available.

**Pass** for a Kaspi group: it finds broken *available* bikes
(`fault_found` and `shown_available` both yes) at ≥ 1.5× the control rate,
with at least 5 of its stations visited. Below that, the group is reported and
dropped from the next walk. One walk of this size is a first measure of the
blind spot, not a verdict on its own.

## Correction (2026-11-23): K2's neighbour prior, and K4 re-run

After the K4 run above, a label-free look at the K2 rates found station-hours
at up to 128 rentals an hour. The neighbour pool was used raw, so a
neighbourhood seen for a minute could set the prior. The pool is now itself
shrunk toward the network mean with the same weight (`alpha = 5` hours)
(`test_a_neighbour_seen_for_a_minute_cannot_set_a_wild_prior`). The K4 test,
re-run once with the fixed rates: **5/460 = 0.011 against 0.008, lift 1.33,
ahead of random at 4 / 23.** Still below 1.5 and 16 / 23: **the verdict stays
FAIL.**

## 2026-11-23: K2 rates on 1–4 Oct, label-free

Shipped rates (every clean interval with a bike, network prior) against K2
(only while ≥ 3 bikes, neighbour prior within 400 m), per station-hour, Lyon,
all of 1–4 Oct. No label was read.

| | Station-hours | 25 % | Median | 75 % | Max |
|---|---|---|---|---|---|
| Shipped | 10,817 | 3.67 | 4.54 | 5.78 | 17.5 |
| K2 | 10,225 | 3.59 | 5.06 | 7.48 | 23.9 |

K2 is higher at 71% of the station-hours both have (median ratio 1.09). That is
the expected direction: time spent with only one or two bikes no longer drags a
station's rate down. 592 station-hours never held 3 bikes and drop out of K2;
the scorer falls back to the station's mean over its other hours. Per type, K2
gives a median of 2.8 mechanical and 4.2 electric rentals an hour.

## 2026-11-23: every method on every label

`python3 -m velib.backtest --save` now writes `backtest_methods.parquet`, and
the validation page shows it under "Every method we tried". Each method picks
its top 20 at each of 24 three-hourly cut-offs (23 for the one-hour label),
and random is the base rate of the same pool. Pooled over cut-offs; lift is
hits over the hits random would expect from the same picks.

| Method | Disabled now | Disabled off the round | Whole station breaks down within 1 h |
|---|---|---|---|
| Dock gap alone | **90.8% (2.23×)**, 24 / 24 | **90.6% (2.27×)**, 24 / 24 | 0.4% (0.56×) |
| Gap and staleness, half each | 56.5% (1.38×), 22 / 24 | 53.5% (1.34×), 20 / 24 | 0.9% (1.11×) |
| Staleness (Kaspi §5.2) | 17.9% (0.44×), 0 / 24 | 17.9% (0.45×), 0 / 24 | 0.9% (1.11×) |
| Staleness, K2 rates *(exploratory)* | 19.2% (0.47×), 0 / 24 | 18.8% (0.47×), 0 / 24 | 1.1% (1.39×) |
| Floor, K3 *(exploratory)* | 29.0% (0.70×), 4 / 24 | 28.8% (0.72×), 4 / 24 | 0.3% (0.39×) |
| Bounce-backs (Kaspi §5.3) | 48.8% (1.20×), 19 / 24 | 48.3% (1.21×), 19 / 24 | 1.3% (1.66×) |
| Random | 40.8% | 39.9% | 0.8% |

What it says:
- The dock gap is the only method well above random on Lyon's label, on and
  off the round. Because the round holds only 4–9 of about 450 open stations,
  "off the round" is nearly the same pool as "disabled now".
- Every Kaspi-type signal (staleness, floor) sits below random on Lyon's label.
  That is what point 2 of the Kaspi plan predicted: they target broken bikes
  the feed still calls available, and Lyon labels those as fine. K2's rates
  move staleness only from 0.44× to 0.47×.
- On the out-of-service label every method is within noise: under 1% of open
  stations go out in an hour, so each row rests on 1–6 hits.
- The floor and K2 rows were built after 1–4 Oct had been used three times.
  They can only be confirmed on days A1 collects, and their real test is the
  blind walk (K1).
