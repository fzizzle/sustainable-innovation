<picture>
  <source media="(prefers-color-scheme: dark)" srcset="velib-explorer/static/brand/docktally-lockup-dark.svg">
  <img src="velib-explorer/static/brand/docktally-lockup.svg" alt="Docktally" height="64">
</picture>

# Vélib' maintenance

**Find the broken bikes before the riders do, using nothing but open data.**

Paris has about 1,400 Vélib' stations, and the city's public feed never says
which bikes are broken. This app reads that feed every minute and works it out.
It produces a ranked morning round for a mechanic, a list of the stations a
rebalancing van should visit, and the evidence behind every flag.

It was built for the SUSI *Bike Sharing Evolution* project at ESILV in autumn
2026.

![The broken bike detector: a map of central Paris with flagged stations in red, and the morning round beside it](docs/images/detector.png)

## The idea in one line

A station's docks hold a bike or stand free. A dock that does neither is
**unaccounted for**: a disabled bike, a broken dock, or a dock that has stopped
reporting.

```
dock gap = capacity − bikes − free docks
```

The feed publishes all three numbers, so the gap is free to compute. In the
best case, a gap that persists means a mechanic is needed there. It catches
bikes and docks the feed has already taken out of service. A broken bike the
feed still counts as available leaves no gap.

## Does it work?

Vélib' does not publish its broken-bike counts, but Lyon's bike-share feed
does, and Lyon uses the same data standard. So the detector was replayed on
Lyon at 24 past moments, each time seeing only the data available then, and
scored against Lyon's own count.

| | Share holding a disabled bike | vs random | Stations per round |
|---|---|---|---|
| **Dispatched round (≥5 unaccounted docks, 3 polls, not dark)** | **93%** (pooled) | **1.8×**, ahead of random at 24 of 24 checks | 9.5 |
| Top 20 by dock gap (benchmark) | 91% | 2.3×, ahead of random at 24 of 24 checks | 20 |
| Random stations | 41% | 1.0× | — |
| Staleness alone (time since a rental) | 18% | 0.4× | 20 |

The dispatched row is pooled over all 229 stations on the round against a
station-weighted random rate of 51% (evening rounds grow to 32–42 stations when
the base rate is 65–70%); its mean per check is 86% (2.2× random). The other
rows are 24-check means.

![Detector validation: precision at each of 24 checks over 2–4 Oct, the dock gap far above random](docs/images/validation.png)

**Every method we tried, side by side.** The validation page scores each
method's top 20 on three questions, each against random stations from the same
pool. On Lyon's label the dock gap alone reaches 91% (2.2× random). Bounce-backs
reach 49% (1.2×). The blend reaches 57% (1.4×). Staleness (19%, 0.5×) and the
floor signal (29%, 0.7×) sit below random, as expected for signals that target
broken bikes the feed still shows as available, which Lyon does not label. The
blind field walk now carries those signals so that they can be tested where
they aim.

Ordering the round by the size of the gap, rather than by a blended score,
reaches about **13% more disabled bikes per round**. That ordering choice was
made on 1–2 Oct and confirmed on 3–4 Oct. All results, including the ones that
did not work, are in [`docs/validation-log.md`](docs/validation-log.md).

## What's inside

The app has five pages in two groups. **Operations** is for the people sent out
today: the detector and rebalancing. **Analysis** is the evidence behind them.

### 1. Broken bike detector

The live dispatch board, and the page the app opens on. The map shows every
station in central Paris. A flagged station is a red circle with a dark ring,
sized by its unaccounted docks. The rule is stated in plain words in the
sidebar: *flag a station with at least 5 unaccounted docks, held for 3
minutes*. The **round** beside the map lists the flagged stations, biggest gap
first or as a walking route, and draws each one as its row of docks:
🟩 mechanical bike, 🟦 electric bike, ⬜ free dock, and a red hatch for
unaccounted (the hatch makes it readable without telling red from green). The
round downloads as a sheet to print or send. A badge beside the title says how
old the data is, so a stale round is never mistaken for a live one. The page
refreshes every minute. Switch off *Follow latest* to replay any poll collected
so far. The URL keeps the view, so a shared link opens the same thing.

Click a station, on the map or in the round, and it opens in place of the
round, where it explains itself: the rule's own arithmetic, laid out as three
cards.

![Why a station is flagged: its docks as they stand, time since a rental, and since when it has been unaccounted for](docs/images/station-why.png)

Below the map is the station's whole day, one row per dock. Each row is
coloured by what its dock held at each poll. The bar at the end of a row shows
how long that dock has sat untouched, and the rentals and returns seen every
ten minutes run underneath.

![A station's day: 33 docks unaccounted all day, with rentals and returns below](docs/images/station-day.png)

### 2. Rebalancing

When the network drains or fills up, and which stations need a van at which
hour.

![Rebalancing: empty and full by hour of day, and the stations that need a van](docs/images/rebalancing.png)

### 3. Detector validation

The backtest above, run live. The page also prepares a **blind field walk** for
Paris. It mixes top-ranked stations with random controls on one sheet, with no
scores on it, so whoever walks it cannot tell which stations are "supposed" to
be broken.

### 4. Historical analysis

How often stations were empty or full in 2020–21 compared with 2026, by hour
and by day type, with a filter by arrondissement.

![Historical analysis: empty and full rates by hour, 2020–21 against 2026](docs/images/historical.png)

### 5. Problem stations

The stations that are chronically empty or full, on a map and in a table.

![Problem stations: a heat map of central Paris by share of time empty or full](docs/images/problem-stations.png)

## Try it

```bash
git clone https://github.com/fzizzle/sustainable-innovation.git
cd sustainable-innovation/velib-explorer
python3 -m pip install -r requirements.txt
streamlit run app.py
```

The repository ships its data, so the app works right away with no API keys.
To collect fresh data from Paris and Lyon every minute, run:

```bash
./run_poller.sh start      # status | stop
```

The test suite has 471 tests and takes about 18 s:

```bash
python3 -m pytest
```

The [app README](velib-explorer/README.md) covers rebuilding the datasets,
hosting on Streamlit Community Cloud, the metric definitions and the method in
full.

## The data

| Source | Covers | Used for |
|---|---|---|
| Live GBFS feeds, Paris and Lyon (collected here) | 1–4 Oct 2026, every 60 s | Detector, validation, rebalancing |
| Upstream Vélib' archive | 26 Nov 2020 → 9 Apr 2021, every 15 min | Historical comparison (collected during lockdown) |

Nobody archived Vélib' between April 2021 and December 2025, and that gap
cannot be filled. Paris data covers the dense centre, roughly the 1st to 11th
arrondissements and 292 stations. Lyon is not clipped, because it is the
validation city.

## Prior work, and what is new here

The closest published method is Kaspi, Raviv & Tzur, "Detection of unusable bicycles in bike-sharing systems", *Omega* 65 (2016) 10–16, doi:10.1016/j.omega.2015.12.003. Its core idea updates each bike's
chance of being unusable every time a rental passes over it, which needs bike
and dock IDs on every trip. The open feed has only station counts, so that core
method cannot run here. What this project calls *staleness* is the paper's
§5.2 add-on (time without a rental at a station that still has bikes), and
*bounce-backs* are its §5.3; both are logged in the
[validation log](docs/validation-log.md#2026-11-23-bounce-back-signal-no-go-on-34-oct),
and neither has passed. The *floor* signal is the nearest count-level version of
the core idea: bikes a station keeps falling to and stopping at while renters
keep arriving.

The paper was tested only in simulation: the operators the authors contacted
had no ground truth. This project scores against a real published label
(Lyon's disabled-bike count) and has a blind field walk ready for Paris. We
found no published method that works from open station counts alone.

## Honest limits

- **Four days of data.** The results hold over 1–4 Oct 2026. More data, and a
  test on days nobody has looked at, come next. See the plan below.
- **The dark-station rule is provisional.** Setting dark stations aside (zero
  bikes and zero free docks) was chosen on 1–4 Oct — before it, the pooled share
  was 84% rather than 93%. It is confirmed only once it holds on days collected
  later (A2).
- **Paris cannot be scored from the feed.** Lyon stands in for it, and on Lyon
  the gap partly rebuilds the label it is scored against. The blind field walk
  is the independent check.
- **A gap does not say what is broken.** It cannot tell a broken bike from a
  broken dock or a dock that is not reporting. Either way, a mechanic should go.
- **Staleness did not help.** The second signal, a Kaspi-style "too long
  without a rental" score, scored below random. It stays in the app as context
  but is off by default.
- **Bounce-backs did not help either.** A bike rented and the same type
  returned within 2 minutes (Kaspi et al. suggest the idea) was tested off the
  dispatched round with a pre-registered stop rule. It was 1.14× random on the
  confirming days, short of the 1.25× needed. At one poll a minute most
  bounces are invisible or coincidental. See the
  [validation log](docs/validation-log.md).

## Built with

Python 3.14 · Streamlit · pandas · pydeck · Plotly · statsmodels · pytest

## Repository

| Path | What it is |
|---|---|
| [`velib-explorer/`](velib-explorer/) | The app, the `velib` package, the collector, the tests and the built datasets |
| [`velib-data/`](velib-data/) | A copy of the 2020–21 upstream archiver, pointed at the live endpoint |
| [`docs/validation-log.md`](docs/validation-log.md) | Every detector result, dated and append-only |
| [`docs/broken-bike-detector-build-log.md`](docs/broken-bike-detector-build-log.md) | Review rulings and open questions from the build |
| [`docs/superpowers/plans/`](docs/superpowers/plans/) | Specs and plans by date. Latest: the [2026-11-22 review fixes](docs/superpowers/plans/2026-11-22-review-fixes.md). Next up: the [improvement plan](docs/superpowers/plans/2026-11-05-improvement-plan.md) |

`velib-explorer` is the default branch. Work happens on short-lived `feat/…`,
`fix/…`, `docs/…` or `data/…` branches and is merged through a pull request.
