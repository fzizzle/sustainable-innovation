#!/usr/bin/env python3
"""
Profile the lovasoa Velib archive (historique_stations.csv, no header).

Two questions the SUSI project actually needs answering:
  1. what does this file really cover (the dataset note's period looks wrong), and
  2. how often is a station empty or full, against the "under 4%, 2% from 2027"
     contractual target reported in Le JDD.

Chunked so it runs in a few hundred MB regardless of file size.
"""
import sys
from collections import defaultdict

import pandas as pd

COLS = ["time", "capacity", "available_mechanical", "available_electrical",
        "station_name", "station_geo", "operative"]

path = sys.argv[1]

rows = 0
ts_min = ts_max = None
timestamps = set()
stations = set()
by_hour = defaultdict(lambda: [0, 0, 0])        # hour -> [obs, empty, full]
by_station = defaultdict(lambda: [0, 0, 0])     # name -> [obs, empty, full]
by_date = defaultdict(lambda: [0, 0, 0])
inoperative = 0
cap_zero = 0

reader = pd.read_csv(path, names=COLS, header=None, chunksize=1_000_000,
                     dtype={"capacity": "int32", "available_mechanical": "int32",
                            "available_electrical": "int32", "station_name": "string",
                            "station_geo": "string", "operative": "string"})

for ch in reader:
    t = pd.to_datetime(ch["time"], format="%Y-%m-%dT%H:%MZ", utc=True, errors="coerce")
    ch = ch.assign(t=t).dropna(subset=["t"])
    rows += len(ch)
    lo, hi = ch["t"].min(), ch["t"].max()
    ts_min = lo if ts_min is None else min(ts_min, lo)
    ts_max = hi if ts_max is None else max(ts_max, hi)
    timestamps.update(ch["t"].unique())
    stations.update(ch["station_name"].dropna().unique())

    bikes = ch["available_mechanical"] + ch["available_electrical"]
    op = ch["operative"].str.strip().str.lower().eq("true")
    inoperative += int((~op).sum())
    cap_zero += int((ch["capacity"] <= 0).sum())

    # Count only stations that are operative and actually have docks: an offline or
    # zero-capacity station is not a rebalancing failure, it is a station that is off.
    valid = op & (ch["capacity"] > 0)
    empty = valid & (bikes == 0)
    full = valid & (bikes >= ch["capacity"])

    g = pd.DataFrame({"hour": ch["t"].dt.hour, "date": ch["t"].dt.date,
                      "name": ch["station_name"], "v": valid.astype("int32"),
                      "e": empty.astype("int32"), "f": full.astype("int32")})
    for key, agg, col in (("hour", by_hour, "hour"), ("name", by_station, "name"),
                          ("date", by_date, "date")):
        s = g.groupby(col)[["v", "e", "f"]].sum()
        for k, r in s.iterrows():
            a = agg[k]
            a[0] += int(r.v); a[1] += int(r.e); a[2] += int(r.f)

tot_obs = sum(v[0] for v in by_hour.values())
tot_e = sum(v[1] for v in by_hour.values())
tot_f = sum(v[2] for v in by_hour.values())

print("=" * 70)
print("COVERAGE")
print("=" * 70)
print(f"rows                  {rows:,}")
print(f"first timestamp       {ts_min}")
print(f"last timestamp        {ts_max}")
print(f"span                  {(ts_max - ts_min).days} days")
print(f"distinct timestamps   {len(timestamps):,}")
print(f"distinct stations     {len(stations):,}")
print(f"rows / timestamp      {rows / max(len(timestamps),1):.0f}")
ts_sorted = pd.Series(sorted(timestamps))
deltas = ts_sorted.diff().dropna().dt.total_seconds() / 60
print(f"median gap (min)      {deltas.median():.0f}")
print(f"gaps > 60 min         {int((deltas > 60).sum()):,}  "
      f"(largest {deltas.max()/60:.1f} h)")
expected = (ts_max - ts_min).total_seconds() / 60 / 15 + 1
print(f"completeness @15min   {len(timestamps)/expected*100:.1f}% of expected snapshots")
print(f"non-operative rows    {inoperative:,} ({inoperative/rows*100:.2f}%)")
print(f"zero-capacity rows    {cap_zero:,} ({cap_zero/rows*100:.2f}%)")

print()
print("=" * 70)
print("EMPTY / FULL  (share of valid station-observations)")
print("=" * 70)
print(f"valid observations    {tot_obs:,}")
print(f"empty (0 bikes)       {tot_e/tot_obs*100:.2f}%")
print(f"full  (0 free docks)  {tot_f/tot_obs*100:.2f}%")
print(f"either               {(tot_e+tot_f)/tot_obs*100:.2f}%")

print()
print("by hour (UTC)      obs        empty%   full%")
for h in sorted(by_hour):
    o, e, f = by_hour[h]
    print(f"  {h:02d}:00        {o:>10,}   {e/o*100:6.2f}  {f/o*100:6.2f}")

print()
print("=" * 70)
print('STATION-LEVEL: how many stations are "frequently" empty or full')
print("=" * 70)
st = pd.DataFrame([(k, v[0], v[1], v[2]) for k, v in by_station.items()],
                  columns=["station", "obs", "empty", "full"])
st = st[st.obs >= 1000]
st["empty_pct"] = st["empty"] / st.obs * 100
st["full_pct"] = st["full"] / st.obs * 100
st["bad_pct"] = st["empty_pct"] + st["full_pct"]
print(f"stations with >=1000 observations: {len(st):,}")
for thr in (25, 50, 75):
    n = int((st.bad_pct > thr).sum())
    print(f"  empty or full more than {thr}% of the time: {n:>4} stations "
          f"({n/len(st)*100:.1f}%)")

print()
print("worst 15 stations, empty or full share of the time")
for r in st.sort_values("bad_pct", ascending=False).head(15).itertuples():
    print(f"  {r.bad_pct:5.1f}%  (empty {r.empty_pct:5.1f} / full {r.full_pct:5.1f})  {r.station}")

st.sort_values("bad_pct", ascending=False).to_csv("archive_station_ranking.csv", index=False)
pd.DataFrame([(k, v[0], v[1], v[2]) for k, v in sorted(by_date.items())],
             columns=["date", "obs", "empty", "full"]).to_csv("archive_daily.csv", index=False)
print("\nwrote archive_station_ranking.csv, archive_daily.csv")
