# Vélib' Data Explorer

Streamlit app for the SUSI Bike Sharing Evolution project (ESILV, Autumn 2026).

## Setup

```bash
cd velib-explorer
python3 -m pip install -r requirements.txt
python3 -m velib.build          # one time, about a minute
streamlit run app.py
```

`python3 -m velib.build --source live` refreshes just the live log. Re-run it
whenever the collector has added data. `--skip-archive` skips the slow 818 MB
conversion.

## Hosting it on Streamlit Community Cloud

The app can be deployed from this repository at <https://share.streamlit.io>:

| Setting | Value |
|---|---|
| Repository | `fzizzle/sustainable-innovation` |
| Branch | `velib-explorer` |
| Main file path | `velib-explorer/app.py` |
| Python | the version closest to 3.14 (Advanced settings) |

Dependencies come from `velib-explorer/requirements.txt`. No secrets are needed.

The hosted copy differs from a local one in three ways:

- **It shows the data that is in the repository.** The host starts from a fresh
  checkout, so the Broken bikes and Live map pages show the snapshots last
  pushed to GitHub. Push new snapshot files to update it.
- **The collector does not last there.** "Start collecting" works, but the host
  puts idle apps to sleep and wipes the disk on every restart, so anything it
  collects is lost. Collect on your own machine and push.
- **The record pages (Overview to Era comparison) show the built datasets that
  are in the repository** (`data/*.parquet`). Rebuild with `python3 -m velib.build`
  and push to update them.

Streamlit reads `.streamlit/config.toml` from the directory it is started in:
`velib-explorer/` locally, the repository root when hosted. The root
`.streamlit/config.toml` is a copy of the app's, and a test keeps them equal;
without it the hosted app would not serve its own fonts. The theme is a setting
of the server, so everyone viewing the hosted app sees the same one.

## The data collector

`../velib-data/` holds a replication of the (dead) upstream Vélib' archiver,
pointed at the endpoint that is actually live. Start and stop it with:

```bash
cd ../velib-data
nohup ./run_logger.sh > /dev/null 2>&1 & disown   # start, 15-min cadence
kill $(cat velib_logger.pid)                       # stop
```

## Datasets

Full verified coverage, caveats and metric definitions are in
`../docs/superpowers/plans/2026-09-25-velib-explorer-spec.md`. In short:

| Source | Covers | Cadence | Watch out for |
|---|---|---|---|
| `archive2021` | 2020-11-26 → 2021-04-09 | 15 min, 61% complete | Lockdown throughout. Not a demand baseline. |
| `kaggle2025` | 2025-12-02 → 2025-12-16 | 5 min, 99.9% complete | Not built here or in the repository (see below). 25 snapshots lost their mechanical/electric split. |
| `live` | 2026-10-01 → 2026-10-04 | 1 min | Short. Only source with a free-dock count. |

Nobody archived Vélib' between April 2021 and December 2025. That gap is real
and cannot be filled.

`python3 -m velib.build` builds every dataset whose raw data is on the machine
and skips the rest, saying which file is missing:

- `archive2021` downloads itself (236 MB, into `velib-data/raw/`).
- `kaggle2025` needs `velib-data/kaggle_velib_dec2025.parquet`. Kaggle blocks
  scripted downloads, so fetch `velib_concat.parquet` by hand from
  `kaggle.com/datasets/adrienmorel97/velib-data` and save it under that name.
  It is not built at present, so the app, hosted or local, has no December
  2025 data and Era comparison compares the archive with the live log only.
- `live` uses the old 15-minute log `velib-data/velib_extended.csv` if it is
  there, and otherwise the collector's own Paris snapshots.

The built files in `data/` are kept in the repository so a fresh clone, and the
hosted app, have them.

## Study area

To keep the data manageable, every **Paris** source — the live detector poller
and all three explorer sources — is clipped to a central-Paris bounding box
(roughly arrondissements 1–11: Châtelet, Marais, République, Bastille and the
big rail stations), the densest, highest-traffic part of the network. The box is
`config.REGION` (lat 48.845–48.875, lon 2.320–2.400); set it to `None` to collect
the whole métropole again. **Lyon is never clipped** — it is the detector's
ground-truth validation city.

## Filtering by arrondissement

Every page of The record has an **Arrondissements** filter in the sidebar. Leave
it empty for the whole study area; the choice follows you from page to page.

A station's arrondissement is worked out from its coordinates (`velib/geo.py`)
against the City of Paris boundaries, shipped as `velib/arrondissements.json`
(source: "Arrondissements", opendata.paris.fr, ODbL). The build splits the
timeline and hourly tables by arrondissement, and the pages add the chosen ones
back together weighted by their readings, so the unfiltered figures are exactly
what they were before the split. Datasets built before this change have no split
and ignore the filter until `python3 -m velib.build` is run again.

## Metrics

Rates are shares of **valid** observations — `operative AND capacity > 0`. An
offline station is not a rebalancing failure.

- `empty` — no bikes.
- `full_proxy` — `bikes >= capacity`. **The only full-ness measure used in any
  cross-source comparison**, since the archive and Kaggle sets publish no
  free-dock count.
- `full_exact` — `docks_free == 0`. Live only, never compared across sources.
- `dock_gap` — `capacity - bikes - docks_free`. Live only. Proxy for broken bikes
  and broken docks. Negative values occur and are shown, not clipped.

## Tests

```bash
python3 -m pytest
```

## Look and feel

The app's look is **Graphite** (neutral dark, one typeface). Three more are kept
in reserve and can be picked from **Theme** in the sidebar: **Nocturne**
(ink-green, serif headlines), **Signal** (condensed capitals, hazard yellow) and
**Papier** (light, for the printed report). The default is `DEFAULT` in
`velib/themes.py`, mirrored in `.streamlit/config.toml` for the first paint. The choice is saved to `data/theme.txt`, so it survives a refresh and a
restart. It is a setting of the app, not of a browser tab: Streamlit's own theme
options are server-wide, so everyone looking at the same server sees the same
theme.

A theme is one entry in `velib/themes.py`. It names its colours by the job they
do — `ok`, `caution`, `fault`, `note`, `accent` … — never by hue, and
`tests/test_themes.py` checks every theme for legibility and completeness. To add
a look, add a `Theme(...)` there; nothing else needs to change. Views never
hard-code a colour; they use:

- **Heat ramp** — `ui.heat_columns(share)` for map dots, `ui.heat_scale()` for
  Plotly continuous colour, `ui.heat_legend(low, high, title)` for the bar under
  a map. Calm → caution → fault.
- **Metrics** — `ui.metric_colors()`: empty is the caution colour, full the note
  colour, either the fault colour.
- **Datasets** — `ui.source_color_map()`: the archive is the "past" colour, the
  live log the "ok" colour.
- **Tables** — `ui.rate_columns(frame)` and `ui.bar_column(label, ceiling)`.
- **Charts** — `ui.chart(fig)`, never `st.plotly_chart` directly: Streamlit's
  default chart theme would repaint the template.
- **Anything else** — `ui.theme()` for the active theme, `ui.rgba(colour, alpha)`
  for a map layer.

Fonts are shipped in `static/fonts` and served by the app itself
(`server.enableStaticServing`), so the pages do not depend on a third-party font
host. Restart Streamlit after changing `.streamlit/config.toml`.

Views live in `views/` and are registered, grouped and titled in `app.py`. The
directory is deliberately not called `pages/`: with that name Streamlit serves a
deep link on a freshly started server without running `app.py`, and the grouped
navigation disappears.

## Known limitation: colliding station names

The cross-era join key is the normalised station name, because the 2020-21
archive publishes no station IDs. French communes reuse square names, so a
handful of keys merge two genuinely different stations — *Place du Général de
Gaulle*, *Place Nelson Mandela*, *Cimetière Communal*, *Verdun - Carnot*. It
affects 7 of 1,375 keys in the archive and 4 of 1,469 in Dec 2025 (~0.4%), and
only the station-level tables; the headline rates are computed from raw rows and
are unaffected. Such a key is identifiable by having about twice as many
observations as the dataset has snapshots.

## Broken-bike detector

Ranks stations for mechanics' morning rounds from public GBFS data alone.

    ./run_poller.sh            # start collecting Paris + Lyon every 60 s
    streamlit run app.py       # "Broken bikes" and "Live map" pages

### Collecting data

The collector is a background process of its own, separate from the app. Once
started it keeps polling until you stop it: refreshing the browser, restarting
Streamlit or closing the terminal does not touch it, and everything it has
collected stays in `data/snapshots/<city>/<date>.parquet`.

    ./run_poller.sh start      # or: python3 -m velib.poller start
    ./run_poller.sh status
    ./run_poller.sh stop

The **Broken bikes** and **Live map** pages show the same thing in the sidebar —
whether it is collecting, how long ago the last successful poll was, how many
polls today holds — with a Start/Stop button that drives the same collector. A
collector that is alive but has written nothing for 5 minutes is shown as
stalled; check `poller.log`. There is only ever one collector: `start` is a
no-op if one is already running. It does **not** survive a reboot — start it
again afterwards. `python3 -m velib.poller run` polls in the foreground instead.

Two signals: the dock gap (`capacity − bikes − free docks`) and a Kaspi staleness
score (`1 − exp(−μ·t)`, μ estimated per station-hour from observed rentals).
Neither signal can tell a broken bike from every other explanation on its own —
the gap cannot tell a broken bike from a broken dock, and staleness cannot tell
a broken bike from a station nobody visits — but on the data collected so far
only the dock gap has actually demonstrated signal; see below.

Validated on Lyon, whose GBFS publishes `num_vehicles_disabled`. Vélib' does not,
which is why Lyon is the test set and Paris is the application. Results and the
honest baselines are in `../docs/validation-log.md`.

### Live map (Les Halles proof of concept)

The **Live map** page colours every renting station in the densest hub — Les
Halles / Châtelet — by how strongly the detector suspects a broken bike, green to
red: colour is the likelihood `w·gap_score + (1−w)·staleness` (a **relative
suspicion index in [0,1], not a calibrated probability**, and unverifiable on
Paris). A flagged station is drawn large with a pale ring, sized by the estimated
broken count `max(dock gap, 0)`, and carries that count as a number on its disc:
how many of its docks are flagged. The headline, the hover card and the station
panel give the same count in words. The rest stay small. A scrubber replays the
collected history; the page auto-refreshes every 60 s, which is as fresh as the
once-a-minute GBFS feed gets. The focus box is `config.LIVE_FOCUS`.

Hovering a station shows its docks, the signals behind its suspicion, and the
rentals seen there that UTC day with the time the count starts from. That total
is a floor, not a trip count: it is inferred from polls about a minute apart, so
a rental and a return inside the same minute cancel out, a rebalancing van's
interval counts for nothing, and nothing is counted while the collector was off.

Above the map, **Follow live** keeps the page on the latest poll; switch it off
and the slider beside it replays any poll collected so far, with everything on
the page (flags, tooltips, the panel below) recomputed as of that moment.

Clicking a station opens a panel under the map with its day so far, one row per
dock: time runs left to right and each row is coloured by what it held at each
poll — a mechanical bike, an electric one, nothing (free), or unaccounted for.
Beneath it are the rentals and returns seen per ten minutes. The clicked station
wears an accent ring; click it again, or click empty map, to close the panel.

The rows are **slots, not the station's numbered docks**. The feed publishes
counts per station and never says which dock is which, so `history.slot_history`
lays the counts onto the rows so that as little as possible changes between
polls, and when a bike leaves it is taken to be the most recent arrival. A row
that holds a bike all day is therefore the *most* that could have sat there
untouched ("Sat all day, at most"), not proof that one did. A blank column is a
break in collection.

On a flagged station, the docks that are flagged — the ones unaccounted for at
the latest poll — are redrawn in red for as long as their current spell has
lasted, and labelled at the end of their row with when it began
(`history.unaccounted_since`). Earlier spells that closed stay amber. A station
that is not flagged shows no red.

Beside each row is that dock's **silence**: how long it has held what it holds,
traced back up to three days (`history.slot_silence`). For a dock holding a bike
the bar is coloured by the chance a working bike would have been rented in that
time: every rental made while it sat passed it over, and a rider choosing at
random among `b` bikes passes a given one over with probability `(b − 1) / b`.
This is the station's staleness put to one dock, computed from the rentals
actually seen rather than from a rate. It inherits the slot model's limit — the
longest-seated bikes are the ones kept seated, so the silence is the most the
counts allow — and it pools mechanical and electric bikes.

Between the header and the chart the panel says **why** the station is, or is
not, flagged — the rule's own arithmetic (`ui.flag_reasons`), as three cards:
the docks as they stand now, one square each, with the unaccounted ones picked
out and the gap score that gives; the minutes since a rental against how many
were expected, and the staleness that gives; and a gauge of what each signal
adds to the suspicion, with the confidence bar marked on it and whether the gap
has held for the polls required. For a flagged station it also lists since when its
flagged docks have been unaccounted for ("since at least" where the spell was
already under way at the day's first poll), and hovering a red cell says the
same for that dock. It cannot say what is physically wrong with a dock — a
broken bike, a broken dock, or one not reporting — because the feed does not.

The sidebar controls and the scrubber position are kept in the URL, so a browser
refresh or a shared link reopens the same view rather than the defaults.

**The baseline is high.** About 40-45% of Lyon stations have a disabled vehicle at
any moment, so random precision@20 is already ~0.40-0.45. Read the lift over
random, never the raw precision.

**The dock gap does the work, not the blend, so it is the default.** A rolling
backtest (`python3 -m velib.backtest`) replays the detector at 12 moments over
1–4 Oct on Lyon, each using only the data known then. Mean precision@20: dock
gap alone 0.92 (2.4x random), 50/50 blend 0.69 (1.7x), staleness alone 0.19
(below random, 0.45x), random 0.41. The gap beat random at every moment and was
never below the blend. Staleness stays below chance with a ten-times weaker
prior too, so it is not just thin data. The Broken bikes and Live map pages
therefore start with the weight on the dock gap alone; the slider still blends
staleness back in. The moments are not independent (a bike that stays broken
counts at several), and Lyon is the only city that can be checked. See
`../docs/validation-log.md`.

**The round is ordered by the absolute dock gap.** The Broken bikes score is
`w·max(gap, 0) + (1−w)·staleness·suspect_bikes`, a count of suspect units, so at
the default `w = 1` a station with 23 unaccounted docks comes before a full one
with 4. The old score, `gap_score × suspect_bikes`, did the reverse; on Lyon the
absolute gap reached about 13% more disabled bikes per round, chosen on 1–2 Oct
and confirmed on 3–4 Oct. The two terms are on their own scales, so the slider
is a weight between two counts, not a 50/50 mix: at `w = 0.5` staleness
dominates. Stations that are not renting go after all the renting ones and are
listed apart from the round: on Lyon they rarely hold a disabled bike. The
blend figures above were measured with the old score; see
`../docs/validation-log.md` for both.

With the weight on the gap alone, likelihood is the gap score, `gap / 6` capped
at 1, so the default confidence bar of 0.75 flags a station only when at least
5 of its docks are unaccounted for.

The live map is a **dispatch tool**, not a browser: a station is **flagged** only
when it is renting, its likelihood clears the sidebar **confidence** bar (default
0.75), and its dock gap has **persisted** for at least K consecutive polls
(default 3 ≈ 3 min, so rebalancing vans and one-poll blips don't trigger it).
The headline is **confidence-weighted units** `Σ L·max(g,0)` over the flagged set,
which discounts each station by its own suspicion rather than summing raw gaps (a
weighted count, not a calibrated expectation — `L` is not a probability).
Unflagged stations are dimmed to context. The methodology panel cites the
staleness (Kaspi–Raviv–Tzur 2016; Poisson/exponential), turnover (empirical-Bayes
shrinkage) and validation (precision@k) methods with links.

**Do not trust `last_reported`.** In both feeds it is a per-station hardware
heartbeat that lags the data badly — it advances for 0-3 stations a minute while
bike counts change for hundreds. The availability numbers are genuinely live at
minute resolution, which is what makes rental inference possible at all.
