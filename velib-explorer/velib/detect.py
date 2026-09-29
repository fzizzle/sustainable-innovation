"""
The detector: two signals, blended into one ranking.

Signal A, the dock gap, is capacity minus bikes minus free docks — docks holding
something unrentable, or broken themselves. Measured on Lyon it over-counts real
disabled equipment by about 2x, because it cannot tell a broken bike from a
broken dock.

Signal B, Kaspi staleness, is the probability that at least one would-be renter
arrived during a no-rental spell: 1 - exp(-mu * t). It cannot tell a broken bike
from a station nobody visits, which is why it is multiplied by demand rather than
used alone.

NOTHING IN THIS MODULE MAY READ disabled_bikes OR disabled_docks. Those are the
test set. test_ranking_never_reads_the_disabled_labels enforces it.
"""

import math

import pandas as pd

RANKING_COLUMNS = (
    "station_id", "city", "station_name", "lat", "lon", "bikes", "capacity",
    "gap", "idle_minutes", "staleness", "gap_score", "score", "suspect_bikes",
    "flags",
)

DEFAULT_WEIGHT_GAP = 0.5
DEFAULT_MIN_BIKES = 1
# Beyond this the gap score saturates: 6 dead docks is not twice as urgent as 3.
GAP_SATURATION = 6.0


def staleness_score(minutes_idle, station_id, hour, rates):
    """
    P(at least one renter arrived during the spell) = 1 - exp(-mu * t).

    Uses the rate for the hour the spell ends in. A spell crossing several hours
    is approximated by that single rate; with spells usually under a couple of
    hours the error is small next to the noise in mu itself.
    """
    rate = rates.get((station_id, int(hour)), 0.0)
    if rate <= 0 or minutes_idle <= 0:
        return 0.0
    return 1.0 - math.exp(-rate * (minutes_idle / 60.0))


def dock_gap(snapshots):
    """capacity - bikes - docks_free. Negative values are preserved for flagging."""
    if snapshots.empty:
        return pd.Series(dtype="Int32")
    return (snapshots["capacity"].astype("Int32")
            - snapshots["bikes"].astype("Int32")
            - snapshots["docks_free"].astype("Int32"))


def spells(events):
    """Minutes since each station's last observed rental, as of its last snapshot."""
    columns = ["station_id", "city", "t_end", "idle_minutes", "bikes_start"]
    if events.empty:
        return pd.DataFrame(columns=columns)

    rows = []
    for (_, station_id), group in events.sort_values("t_end").groupby(
            ["city", "station_id"]):
        latest = group.iloc[-1]
        rented = group[group["rentals"].fillna(0) > 0]
        if rented.empty:
            # never seen renting in the window: idle for the whole observed span
            idle = (latest["t_end"] - group.iloc[0]["t_start"]).total_seconds() / 60.0
        else:
            idle = (latest["t_end"] - rented.iloc[-1]["t_end"]).total_seconds() / 60.0
        rows.append({
            "station_id": station_id, "city": latest["city"],
            "t_end": latest["t_end"], "idle_minutes": float(max(idle, 0.0)),
            "bikes_start": latest["bikes_start"],
        })
    return pd.DataFrame(rows, columns=columns)


def rank_stations(snapshots, events, rates, weight_gap=DEFAULT_WEIGHT_GAP,
                  min_bikes=DEFAULT_MIN_BIKES, gap_saturation=GAP_SATURATION):
    """
    One row per station, worst first.

    score = (weight_gap * gap_score + (1 - weight_gap) * staleness) * suspect_bikes
    """
    if snapshots.empty:
        return pd.DataFrame(columns=list(RANKING_COLUMNS))

    # drop_duplicates, not groupby().last(): GroupBy.last() takes the last
    # non-null value per column independently, so it can assemble a row from
    # several timestamps. This takes the whole latest row.
    latest = (snapshots.sort_values("ts")
              .drop_duplicates(subset=["city", "station_id"], keep="last")
              .reset_index(drop=True))
    latest["gap"] = dock_gap(latest)

    idle = spells(events).set_index("station_id")["idle_minutes"]
    latest["idle_minutes"] = latest["station_id"].map(idle).fillna(0.0)

    # Key the rate lookup on the hour the idle spell *started*, not the hour of
    # the latest poll: a spell that has been running since 8:55 and is observed
    # at 9:02 is exposure accrued mostly in the 8:00 hour, and using the poll's
    # hour would silently zero out the signal whenever a spell straddles the
    # boundary (rates has no entry for the other hour).
    spell_start = latest["ts"] - pd.to_timedelta(latest["idle_minutes"], unit="m")
    hours = spell_start.dt.hour
    latest["staleness"] = [
        staleness_score(m, s, h, rates)
        for m, s, h in zip(latest["idle_minutes"], latest["station_id"], hours)
    ]

    gap_positive = latest["gap"].astype("Float64").fillna(0).clip(lower=0)
    latest["gap_score"] = (gap_positive / gap_saturation).clip(upper=1.0).astype(float)

    # How many bikes could plausibly be the broken ones.
    latest["suspect_bikes"] = (latest["bikes"].astype("Float64").fillna(0)
                               + gap_positive).astype(float)

    blended = (weight_gap * latest["gap_score"]
               + (1.0 - weight_gap) * latest["staleness"])
    latest["score"] = (blended * latest["suspect_bikes"]).astype(float)

    flags = []
    for row in latest.itertuples():
        marks = []
        if pd.notna(row.gap) and row.gap < 0:
            marks.append("negative_gap")
        if not bool(row.is_renting):
            marks.append("not_renting")
        if pd.isna(row.last_reported):
            marks.append("no_last_reported")
        else:
            age = (row.ts - row.last_reported).total_seconds() / 60.0
            if age > 60:
                marks.append("stale_feed")
        flags.append(",".join(marks))
    latest["flags"] = flags

    ranked = latest[latest["bikes"].astype("Float64").fillna(0) >= min_bikes]
    ranked = ranked.sort_values("score", ascending=False)
    return ranked[list(RANKING_COLUMNS)].reset_index(drop=True)
