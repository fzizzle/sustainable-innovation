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
| `kaggle2025` | 2025-12-02 → 2025-12-16 | 5 min, 99.9% complete | 25 snapshots lost their mechanical/electric split. |
| `live` | 2026-09-25 → | 15 min | Short. Only source with a free-dock count. |

Nobody archived Vélib' between April 2021 and December 2025. That gap is real
and cannot be filled.

## Study area

To keep the data manageable, every **Paris** source — the live detector poller
and all three explorer sources — is clipped to a central-Paris bounding box
(roughly arrondissements 1–11: Châtelet, Marais, République, Bastille and the
big rail stations), the densest, highest-traffic part of the network. The box is
`config.REGION` (lat 48.845–48.875, lon 2.320–2.400); set it to `None` to collect
the whole métropole again. **Lyon is never clipped** — it is the detector's
ground-truth validation city.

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

Every colour and font lives in `velib/ui.py` (plus `.streamlit/config.toml` for
the canvas-drawn tables). Views never hard-code a hex; they use:

- **Heat ramp** — `ui.heat_columns(share)` for map dots, `ui.HEAT_SCALE` for
  Plotly continuous colour, `ui.heat_legend(low, high, title)` for the bar under
  a map. Mint → amber → red.
- **Metrics** — `ui.METRIC_COLORS`: empty is amber, full is sky, either is red.
- **Datasets** — `ui.SOURCE_COLORS` / `ui.source_color_map()`: the archive is
  sage, Dec 2025 sky, the live log mint.
- **Tables** — `ui.rate_columns(frame)` and `ui.bar_column(label, ceiling)`.
- **Charts** — `ui.chart(fig)`, never `st.plotly_chart` directly: Streamlit's
  default chart theme would repaint the template.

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

The **Live map** page highlights every station in the densest hub — Les Halles /
Châtelet — by how strongly the detector suspects a broken bike: colour is the
likelihood `w·gap_score + (1−w)·staleness` (a **relative suspicion index in
[0,1], not a calibrated probability**, and unverifiable on Paris), and circle
size is the estimated broken count `max(dock gap, 0)`. A scrubber replays the
collected history; the page auto-refreshes every 60 s, which is as fresh as the
once-a-minute GBFS feed gets. The focus box is `config.LIVE_FOCUS`.

The sidebar controls and the scrubber position are kept in the URL, so a browser
refresh or a shared link reopens the same view rather than the defaults.

**The baseline is high.** About 40-45% of Lyon stations have a disabled vehicle at
any moment, so random precision@20 is already ~0.40-0.45. Read the lift over
random, never the raw precision.

**On the data collected so far, the dock gap does the work, not the blend.**
The blend-weight sweep (`velib.sweep.sweep_weights`) shows precision@20 rising
monotonically as the weight shifts from staleness toward the dock gap, not
peaking in the middle — the gap alone is significant (binomial p <= 0.0005),
the 50/50 blend is weaker, and staleness alone has not beaten chance yet.
Staleness has not had enough hours of data for a fair test, not been
disproven. See `../docs/validation-log.md` for the numbers and the caveats.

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
