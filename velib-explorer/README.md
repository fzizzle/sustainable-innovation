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

## Known limitation: colliding station names

The cross-era join key is the normalised station name, because the 2020-21
archive publishes no station IDs. French communes reuse square names, so a
handful of keys merge two genuinely different stations — *Place du Général de
Gaulle*, *Place Nelson Mandela*, *Cimetière Communal*, *Verdun - Carnot*. It
affects 7 of 1,375 keys in the archive and 4 of 1,469 in Dec 2025 (~0.4%), and
only the station-level tables; the headline rates are computed from raw rows and
are unaffected. Such a key is identifiable by having about twice as many
observations as the dataset has snapshots.
