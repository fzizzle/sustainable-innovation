# Vélib' Data Explorer — Spec

**Course:** SUSI Sustainable Innovation (MESISI473326), ESILV, Autumn 2026
**Project:** Bike Sharing Evolution — Vélib' maintenance and rebalancing
**Written:** 2026-09-25

## Purpose

A Streamlit app for exploring the three Vélib' station-availability datasets the
team has assembled, to be used from Block 2 (2026-09-25) through Demo Day
(2026-12-04). It must answer, with evidence the team can screenshot into a pitch:

1. How often is a Vélib' station empty or full, and when?
2. Which stations fail chronically, and where are they?
3. Has the failure mode changed between 2020-21 and now?
4. Does station elevation explain the pattern? (The brief's case study 1 turns on
   uphill "altitude" stations and bonus minutes.)

## The three datasets — verified 2026-09-25

All figures below were measured, not assumed. Do not re-derive them; do assert
them in tests where cheap.

### A. lovasoa archive (`archive2021`)

- Source: `github.com/lovasoa/historique-velib-opendata`, release tag `new`,
  asset `stations.zip` (236,010,999 bytes, sha256
  `ccdb67732d0cd69f5611d9c070c03d7f5fb3b0e272fc9f31632cdaaab1e7a01c`).
- The README's advertised URL (`releases/download/latest/stations.zip`) is **404**.
  The upstream collector has been silently dead since 2021 because the host it
  calls (`smoove.pro`) no longer resolves.
- Contains one file, `historique_stations.csv`, 817,854,669 bytes, **no header**.
- Columns, in order: `time, capacity, available_mechanical, available_electrical,
  station_name, station_geo, operative`.
  `time` is `%Y-%m-%dT%H:%MZ`. `station_geo` is `"lat,lon"` to 5 dp, quoted.
  `operative` is the string `True`/`False`.
- **10,986,730 rows**, **2020-11-26T12:59Z → 2021-04-09T14:37Z** (134 days),
  7,866 distinct timestamps, **1,399 distinct station names**.
- Nominally 15-minute cadence but only **61.1%** complete; median gap 21 min;
  175 gaps over an hour, largest 91.8 h.
- **No station_id.** Name and coordinates are the only identity.
- Covers France's second lockdown, the winter curfews and the start of the third
  lockdown. Not a normal-demand baseline. Every chart built on it must say so.

### B. Kaggle December 2025 (`kaggle2025`)

- Source: `kaggle.com/datasets/adrienmorel97/velib-data`, file
  `velib_concat.parquet` (55,133,541 bytes). Kaggle blocks scripted access behind
  reCAPTCHA; the file was downloaded by hand.
- Local copy: `velib-data/kaggle_velib_dec2025.parquet`.
- **6,353,181 rows**, 14 columns, **2025-12-02 → 2025-12-16** (15 days),
  **1,503 stations**, **5-minute** bins, **99.9%** complete, zero gaps over 1 h.
- Columns: `ts_utc, tbin_utc, station_id, bikes, capacity, mechanical, ebike,
  status, lat, lon, name, temp_C, precip_mm, wind_mps`.
- `status` is `OK` (6,198,895) or `CLOSED` (154,286).
- `station_id` joins to the live GBFS feed: **1,497 of 1,503** overlap. Same feed,
  same id space.
- Weather is joined per row but has almost no range: precipitation maxes at
  **1.9 mm** across all 15 days. It is drizzle, not rain. **Do not build
  rain-related conclusions on it.** Surface the columns; caveat them in the UI.
- **Known defect — the type split is lost in 25 snapshots.** In 35,836 rows
  (0.56%), `mechanical` and `ebike` are both 0 while the published `bikes` total
  is non-zero. The reverse never occurs. The affected rows are not scattered:
  they are 25 whole 5-minute bins out of 4,227, spread over 9 days between
  2025-12-02 20:55 and 2025-12-15 10:30, each hitting essentially the entire
  network (1,386-1,459 stations, median 1,440). It is a scrape artifact — the
  collector captured `num_bikes_available` but not the
  `num_bikes_available_types` array.
  **Therefore `bikes` is authoritative and the split must be nulled, not zeroed,
  for those rows.** Deriving `bikes = mechanical + ebike` instead invents 35,836
  phantom empty stations and reports the empty rate as **2.94% instead of the
  true 2.36%** — a 25% overstatement of the headline metric. Any fleet-mix
  (mechanical vs electric) analysis must exclude the nulled rows rather than
  counting them as zero.
- Provenance is undocumented by the uploader. The station_id join is the only
  evidence it came from the official feed. Cite it as a third-party scrape.

### C. Live logger (`live`)

- Collected by `velib-data/velib_fetch.py`, this team's replication of the
  upstream collector, pointed at the endpoint that is actually live:
  `https://velib-metropole-opendata.smovengo.cloud/opendata/Velib_Metropole`.
- Started **2026-09-25T12:23Z**. Grows at 96 snapshots/day, ~1,519 rows each.
- Two outputs:
  - `velib-data/historique_stations.csv` — byte-identical to dataset A's schema,
    so rows concatenate onto the archive directly.
  - `velib-data/velib_extended.csv` — has a header, and adds `station_code`,
    `station_id`, `num_docks_available`, `dock_gap`, `is_installed`,
    `is_renting`, `is_returning`, `last_reported`.
- **Only source with `num_docks_available`**, hence the only one supporting the
  dock-gap metric (capacity − bikes − free docks), the proxy for broken bikes and
  broken docks. Measured 3.08% of 49,874 docks on 2026-09-25.

## Cross-dataset identity

- A↔B/C must join on **normalised station name**: 1,298 of 1,396 archive names
  match Kaggle (93%). Coordinate matching at 3 dp (~110 m) gives 1,295 — no
  better, and it merges genuinely distinct neighbouring stations. Name is the key;
  coordinates are a validation check, not a fallback that silently fires.
- B↔C join on `station_id` (1,497/1,503).
- Network churn is real and must be shown, not hidden: 98 stations in the archive
  are gone by Dec 2025; 202 Dec 2025 stations are new since 2021; 23 more are new
  since Dec 2025.

## Metric definitions

These must be identical across sources or the era comparison is meaningless.

- `valid` — `operative AND capacity > 0`. All rates are shares of valid
  observations. An offline or zero-capacity station is not a rebalancing failure.
- `empty` — `valid AND bikes == 0`.
- `full_proxy` — `valid AND bikes >= capacity`. **The only full-ness measure used
  in any cross-source comparison**, because A and B have no free-dock count.
- `full_exact` — `valid AND docks_free == 0`. Live only. More accurate, never
  compared against A or B.
- `dock_gap` — `capacity - bikes - docks_free`. Live only. Negative values occur
  (12 stations on 2026-09-25) and must be surfaced, not clipped away.

Reference values a correct implementation reproduces:

| | archive2021 | kaggle2025 |
|---|---|---|
| empty | 2.47% | 2.36% |
| full_proxy | 0.69% | 0.97% |
| either | 3.16% | 3.34% |
| stations bad >25% of time | 2 of 1,377 | 10 of 1,466 |

## Requirements

**R1 — Load all three sources** through one interface returning one schema.
Loading must not require the 818 MB CSV to be re-parsed on every run.

**R2 — Overview page**: per-source coverage (range, rows, stations, cadence,
completeness), stated caveats, and network churn between eras.

**R3 — Time patterns**: empty and full_proxy rates by hour of day, by day of
week, and over the calendar span, per source, on one comparable axis.

**R4 — Station explorer**: sortable ranking of stations by share of time empty or
full, filterable by source and minimum observation count, with a per-station
detail view showing its own time profile.

**R5 — Map**: all ~1,500 stations positioned, coloured by failure rate, sized by
capacity, with hour-of-day scrubbing so the user can watch the morning drain.
Must include an elevation layer (see R6).

**R6 — Elevation**: fetch per-station ground elevation from the Open-Meteo
elevation API (`api.open-meteo.com/v1/elevation`, free, no key, batches of 100,
verified working 2026-09-25) and cache it to disk. Use it to test the uphill-drain
hypothesis: correlate elevation against share of time empty.

**R7 — Era comparison**: archive2021 vs kaggle2025 vs live side by side on
identical metrics, with the sample-size and lockdown caveats displayed inline,
and the list of stations chronically bad in both eras (Gambetta – Tourelles and
Pyrénées – Ménilmontant are known members).

**R8 — Collector robustness**: the live logger must survive transient network
failures. A DNS blip at 2026-09-25T12:38Z lost a snapshot because the retry budget
was ~15 s and a failed run is simply skipped.

## Out of scope

- Trip-level data. No Vélib' trip dataset is public; all three sources are
  station-state snapshots.
- Rebalancing-van inference (Byrd et al.). Interesting, but needs its own spec.
- Anything requiring the 2021-04 → 2025-12 gap to be filled. It cannot be; no
  public archive covers it.
- Deployment. The app runs locally via `streamlit run`.
