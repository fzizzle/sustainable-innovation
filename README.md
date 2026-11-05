# Sustainable Innovation: Vélib' maintenance

Coursework for the SUSI *Bike Sharing Evolution* project (ESILV, Autumn 2026).
The question: using only public open data, can we tell a Vélib' maintenance
team **which stations need a mechanic, which need a van, and why**?

The answer so far is a Streamlit app with a broken-bike detector. The detector
ranks stations by the **dock gap**, the number of docks that hold neither a
bike nor a free space (`capacity − bikes − free docks`). Lyon's feed publishes
how many bikes are disabled at each station, so we can check the detector
there. In a rolling backtest over 1–4 Oct 2026, its top 20 stations held a
disabled bike about 90% of the time. Random picks managed about 41%, so that
is roughly 2.3× better than chance.

## Repository layout

| Path | What it is |
|---|---|
| [`velib-explorer/`](velib-explorer/) | The app, its `velib` package, the collector (`velib.poller`), tests and the built datasets. **Start here:** its [README](velib-explorer/README.md) covers setup, pages, data and method. |
| [`velib-data/`](velib-data/) | A copy of the 2020–21 upstream archiver, rewritten for the live endpoint (15-minute Paris log), plus a one-off analysis of the archive. |
| [`docs/validation-log.md`](docs/validation-log.md) | Every detector result, dated and append-only. Old entries stay when newer ones replace them. |
| [`docs/broken-bike-detector-build-log.md`](docs/broken-bike-detector-build-log.md) | Review rulings and open questions from building the detector. |
| [`docs/superpowers/plans/`](docs/superpowers/plans/) | Specs and implementation plans, one file each, named by date. The newest is the [improvement plan of 2026-11-05](docs/superpowers/plans/2026-11-05-improvement-plan.md). |

## Quick start

```bash
cd velib-explorer
python3 -m pip install -r requirements.txt
streamlit run app.py            # the built datasets are in the repo
python3 -m pytest               # 361 tests, about 15 s
```

To collect fresh data (Paris and Lyon, every 60 s), run
`./run_poller.sh start`. To rebuild the record datasets, run
`python3 -m velib.build`. Both are described in the
[app README](velib-explorer/README.md).

## Data at a glance

| Source | Covers | Notes |
|---|---|---|
| 2020–21 archive | 2020-11-26 → 2021-04-09 | Collected during lockdown, so it is not a normal demand baseline |
| Collected snapshots | 2026-10-01 → 2026-10-04 | Paris and Lyon, 1-minute polls. The detector runs on these. |

Nobody archived Vélib' between April 2021 and December 2025, and that gap
cannot be filled. Paris data covers central Paris only (roughly the 1st to 11th
arrondissements). Lyon is not clipped, because it is the validation city.

## Branches

`velib-explorer` is the default branch and holds the latest stable work.
Everything else lives on a short-lived branch named by type, such as
`feat/…`, `fix/…`, `docs/…` or `data/…`, and is merged through a pull request.
GitHub deletes a branch once its pull request is merged.
