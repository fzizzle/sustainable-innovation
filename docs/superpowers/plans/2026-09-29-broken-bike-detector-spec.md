# Broken-bike detector — spec

**Origin:** Idea 4 of `40 Projects/SUSI Bike Sharing Evolution/SUSI solution ideas - research
and plan.md` in the Obsidian vault. That note is the authority on evidence and
citations; this file is the engineering contract distilled from it, so the plan
can travel with a spec.

**Course deliverable:** Block 7, **MFP — feasibility**, Friday 2026-11-06. The
point of this build is to make feasibility demonstrable rather than asserted:
the whole thing runs on public data we already have.

---

## Problem

A Vélib' bike with a flat tyre or dead brakes still counts as `num_bikes_available`.
The rider finds out at the dock. Mechanics' morning rounds are not driven by any
public signal, and the operator publishes no disabled-bike counts.

## What we build

A ranked list of stations for mechanics' morning rounds, produced from public
GBFS station data alone, combining two independent signals, and **validated on a
city whose feed publishes the ground truth**.

## The two signals

**Signal A — dock gap.** `capacity − bikes_available − docks_available`. Docks
that hold something unrentable, or are themselves broken.

**Signal B — Kaspi staleness.** A long spell with no rental at a station that has
bikes and normally has demand implies its bikes cannot be ridden
(Kaspi, Raviv & Tzur 2016, *Omega* 65:10–16). Score = probability at least one
renter arrived during the spell = `1 − exp(−Σ μ_h · t_h)`.

Neither signal alone is trustworthy. The gap cannot separate a broken bike from a
broken dock. Staleness cannot separate a broken bike from a station nobody visits.

## Ground truth: Lyon

Vélo'v (JCDecaux, GBFS v3) publishes `num_vehicles_disabled` and
`num_docks_disabled`. Vélib' does not. So Lyon is the labelled set the method is
scored on, and Paris is where it is applied.

Measured live 2026-09-29: 465 stations, 9,660 docks, **318 disabled vehicles and
21 disabled docks**, 207 stations with at least one disabled vehicle.

**The gap alone over-counts by about 2×.** Same reading: positive dock gap summed
to **685** against **334** labelled disabled units — ratio 2.05. The vault note
measured 754 against 315 (ratio 2.39) on the same day. This ratio is the reason
Signal B has to exist, and reproducing it is the first validation checkpoint.

## Feed dialects

The two cities do not speak the same GBFS, and the differences are load-bearing.

| | Paris (Vélib'/Smovengo) | Lyon (Vélo'v/JCDecaux) |
|---|---|---|
| GBFS version | v2-style | v3 |
| Endpoint | `velib-metropole-opendata.smovengo.cloud/opendata/Velib_Metropole/` | `api.cyclocity.fr/contracts/lyon/gbfs/v3/` |
| Type split | `num_bikes_available_types: [{mechanical:n},{ebike:n}]` | `vehicle_types_available: [{vehicle_type_id,count}]` |
| Type ids | `mechanical`, `ebike` | `mechanical`, `electrical` |
| `last_reported` | epoch int | ISO-8601 string |
| Station id | `stationCode` (string) + `station_id` (int) | `station_id` (string) |
| Station name | plain string | `[{text, language}]` |
| Disabled counts | **absent** | **present** |
| Totals field | `num_bikes_available` | `num_vehicles_available` |

## Known data defects that must be handled, not ignored

- **`last_reported` is not a freshness marker and must never be used as one.**
  It looks alarming at first glance: measured 2026-09-29, Paris median age 23.7
  min, p25 22.7, p75 25.7, 0% fresher than 15 minutes, and one Lyon station
  stamped 11 hours back. But a 12-minute two-city probe at 60-second intervals
  showed that between consecutive polls **`last_reported` advances for only 0–3
  stations, while the bike counts change for 165–319 Paris and 84–133 Lyon
  stations**. The field is a per-station hardware heartbeat (443 distinct values
  across 1,519 Paris stations, so not a single batch stamp), and it lags the data
  badly.

  **The availability numbers themselves are genuinely live at minute
  resolution.** Cross-check: Vélib' runs ~141,100 trips/day (Agemob, May 2024) =
  ~98 trips/min, touching up to ~196 stations per minute counting both departure
  and arrival. The observed 165–319 sits right on that. The feed is real.

  Consequence for the method: **rental inference is viable in both cities at
  1–2 minute polling**, and any freshness guard keyed on `last_reported` would
  discard almost the entire dataset. Judge a dead feed by whether the data moved
  network-wide, not by this field.
- **Negative dock gaps occur.** 15 stations on 2026-09-25 in Paris; 0 in Lyon on
  2026-09-29. A negative gap is a data error and must be flagged, not clipped
  silently.
- **One Paris station reports an absurd `last_reported`** (max age ~2.9 million
  minutes, i.e. a zero or sentinel timestamp). Guard against it.
- **Vélib' publishes no bike IDs and no trip data**, so every method must work at
  station level. Individual bikes cannot be tracked.
- **Demand is censored at stations that are often empty**: you cannot observe
  rentals that could not happen. Rate estimation must use only periods when the
  station actually had a bike of that type.

## Method

1. Poll `station_status` for both cities at a fixed interval, storing every
   snapshot with the type split and the feed's own `last_reported`.
2. Infer rentals between consecutive snapshots of the same station: bikes down
   and docks up by the same amount is a departure. Anything else — a van, a
   capacity change, a dock going out of service — is ambiguous and is excluded
   from exposure rather than counted as zero demand.
3. Estimate an hourly rental rate `μ` per station per hour-of-day, using only
   exposure when that station had bikes. Shrink toward the network mean, because
   a week of data gives most station-hours very few events.
4. Score staleness: `1 − exp(−Σ μ_h · t_h)` over the hours the no-rental spell
   spans.
5. Score the dock gap, weighted by how long it has persisted.
6. Rank by a combination of the two, times the number of suspect bikes.
7. Flag negative gaps, stale `last_reported` and non-renting stations as data
   quality rather than faults.

Every threshold — interval, minimum bikes, shrinkage strength, blend weight — is
a tunable parameter, not a constant buried in code.

## Validation, and what would make this fail

Run the detector on Lyon **blind** — never reading `num_vehicles_disabled` in the
scoring path — then score the ranking against it.

Primary metric: **precision@20**, the share of the top 20 ranked stations that
really have at least one disabled vehicle.

It must beat all three baselines, or the method is not worth pitching:

| Baseline | Why it is the bar |
|---|---|
| Random station order | Floor |
| Dock gap alone | The trivial method anyone could write in an afternoon |
| Staleness alone | Kaspi without the gap |

The honest null result is live: 207 of 465 Lyon stations (44.5%) currently have a
disabled vehicle, so **random precision@20 is already ~0.45**. A combined score
that scores 0.5 has demonstrated nothing. State this prominently — the baseline
being high is the most likely way this idea quietly fails.

## Paris validation: the walk

Lyon proves the method where labels exist. Paris is where it would be used and has
no labels, so the ground truth is a person trying to rent the bikes. The project's
own MFP definition for this idea is "precision@20 on Lyon **and hit rate at the top
Paris stations**", and the test is the top 10 ranked stations against 10 random
controls.

**The walkers must be blinded.** The vault protocol says to note the dock gap and
score for each station before leaving; that cannot go on the sheet the walkers
carry, because someone who knows which station is supposed to be broken will look
harder at it and produce the result the test exists to earn. Scores go in a key
file opened only when results are entered.

The comparison that matters is the *difference* between the ranked group and the
controls, not the absolute hit rate. A ranked hit rate of 70% means nothing if the
controls also score 70%.

## Explicitly out of scope

- Idea 5 (reporter trust scores) and Idea 6 (fix at the station). They chain with
  this but are separate concepts.
- Predicting *which* bike is broken. No bike IDs exist in the feed.
- Any claim that the operator does not already do this internally. Smovengo has
  known which bikes are locked for maintenance since 2021. The defensible pitch
  is the bikes the feed still shows as available, and an independent audit for
  Agemob.
