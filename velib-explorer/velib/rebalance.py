"""
Where and when stations run empty or full, and where bikes drain or pile up.

Works on the collector's minute-apart polls. Each poll stands for the time until
the station's next poll, capped at config.MAX_POLL_MINUTES so a gap in collection is not
credited to whatever state the station was in before it. Only renting stations
count: a station out of service is a maintenance problem, not a rebalancing one.

Empty is bikes == 0; full is docks_free == 0 (the exact measure, live data only;
see README, Metrics). A station whose docks are all broken can be both.
"""

import numpy as np
import pandas as pd

from velib import config, geo

POLL_MINUTES = 1.0       # what the last poll of a station stands for

EMPTY = "empty"
FULL = "full"


def flag(snapshots):
    """The snapshots sorted by station and time, with minutes, renting, empty,
    full and hour (Paris time) added. Does not mutate the input."""
    out = snapshots.sort_values(["station_id", "ts"]).reset_index(drop=True)
    following = out.groupby("station_id", sort=False)["ts"].shift(-1)
    minutes = (following - out["ts"]).dt.total_seconds() / 60.0
    out["minutes"] = minutes.fillna(POLL_MINUTES).clip(upper=config.MAX_POLL_MINUTES)

    capacity = out["capacity"].astype("Int32")
    renting = (out["is_installed"].astype(bool) & out["is_renting"].astype(bool)
               & (capacity > 0).fillna(False).astype(bool))
    out["renting"] = renting
    out["empty"] = renting & (out["bikes"] == 0).fillna(False).astype(bool)
    out["full"] = renting & (out["docks_free"] == 0).fillna(False).astype(bool)
    out["hour"] = config.local(out["ts"]).dt.hour
    return out


def _shares(frame, keys):
    """Renting minutes and the share of them empty, full and either, by keys."""
    live = frame[frame["renting"]]
    weights = pd.DataFrame({
        "minutes": live["minutes"],
        "empty_min": live["minutes"] * live["empty"],
        "full_min": live["minutes"] * live["full"],
        "either_min": live["minutes"] * (live["empty"] | live["full"]),
    })
    summed = weights.groupby([live[key] for key in keys]).sum()
    for name in ("empty", "full", "either"):
        summed[f"{name}_pct"] = summed[f"{name}_min"] / summed["minutes"] * 100
    return summed


def by_hour(flagged):
    """Share of renting station-time empty, full and either, by hour of day (Paris time).
    Indexed by the hours that have data."""
    hourly = _shares(flagged, ["hour"])
    return hourly[["minutes", "empty_pct", "full_pct", "either_pct"]]


def summary(flagged, hourly):
    """Headline numbers: overall shares and the hour when most station-time is
    empty or full."""
    live = flagged[flagged["renting"]]
    total = live["minutes"].sum()

    def pct(mask):
        return float((live["minutes"] * mask).sum() / total * 100) if total else np.nan

    worst = hourly["either_pct"].idxmax() if not hourly.empty else None
    return {
        "empty_pct": pct(live["empty"]),
        "full_pct": pct(live["full"]),
        "either_pct": pct(live["empty"] | live["full"]),
        "worst_hour": None if worst is None else int(worst),
        "worst_pct": np.nan if worst is None else float(hourly.loc[worst, "either_pct"]),
    }


def spells(flagged):
    """One row per unbroken run of empty (or full) polls at a station: its state,
    start and length in minutes. Not renting, any other state, or a collection
    break longer than config.MAX_POLL_MINUTES ends a run. A station both empty
    and full counts as empty."""
    state = pd.Series(np.where(flagged["empty"], EMPTY,
                               np.where(flagged["full"], FULL, "")),
                      index=flagged.index)
    keep = state != ""
    if not keep.any():
        return pd.DataFrame(columns=["station_id", "state", "start", "minutes"])
    station = flagged["station_id"]
    previous = flagged.groupby("station_id", sort=False)["ts"].shift(1)
    gap = (flagged["ts"] - previous).dt.total_seconds() / 60.0
    starts = ((state != state.shift()) | (station != station.shift())
              | (gap > config.MAX_POLL_MINUTES))
    run = starts.cumsum()
    grouped = flagged[keep].groupby(run[keep], sort=False)
    out = pd.DataFrame({
        "station_id": grouped["station_id"].first(),
        "state": state[keep].groupby(run[keep], sort=False).first(),
        "start": grouped["ts"].first(),
        "minutes": grouped["minutes"].sum(),
    })
    return out.reset_index(drop=True)


def _peak_hour(flagged, column):
    """Per station, the hour of day with the most minutes in `column`; absent
    where there are none."""
    hit = flagged[flagged[column]]
    if hit.empty:
        return pd.Series(dtype="Int64")
    by = hit.groupby(["station_id", "hour"])["minutes"].sum().reset_index()
    best = by.loc[by.groupby("station_id")["minutes"].idxmax()]
    return best.set_index("station_id")["hour"].astype("Int64")


def station_table(flagged):
    """One row per station, most time empty or full first: share of renting time
    empty, full and either; the hour (Paris time) each most often happens; the mean
    and the longest length in minutes of an empty and a full spell; and the arrondissement."""
    shares = _shares(flagged, ["station_id"])
    places = flagged.groupby("station_id").agg(
        station_name=("station_name", "last"), lat=("lat", "first"),
        lon=("lon", "first"), capacity=("capacity", "median"))
    table = places.join(shares, how="inner")

    table["empty_hour"] = _peak_hour(flagged, "empty").reindex(table.index)
    table["full_hour"] = _peak_hour(flagged, "full").reindex(table.index)

    runs = spells(flagged)
    mean = runs.groupby(["station_id", "state"])["minutes"].mean().unstack()
    mean = mean.reindex(columns=[EMPTY, FULL])
    table["empty_spell"] = mean[EMPTY].reindex(table.index).astype(float)
    table["full_spell"] = mean[FULL].reindex(table.index).astype(float)
    longest = runs.groupby(["station_id", "state"])["minutes"].max().unstack()
    longest = longest.reindex(columns=[EMPTY, FULL])
    table["longest_empty"] = longest[EMPTY].reindex(table.index).astype(float)
    table["longest_full"] = longest[FULL].reindex(table.index).astype(float)

    table["arrondissement"] = [
        geo.label(n) for n in geo.arrondissement_of(table["lat"], table["lon"])]
    table = table.sort_values(["either_pct", "empty_pct"], ascending=False)
    columns = ["station_name", "arrondissement", "capacity", "minutes",
               "empty_pct", "full_pct", "either_pct", "empty_hour", "full_hour",
               "empty_spell", "full_spell", "longest_empty", "longest_full"]
    return table[columns].reset_index()


def _arrondissements(snapshots):
    """{station_id: arrondissement number} from each station's first position."""
    places = snapshots.groupby("station_id")[["lat", "lon"]].first()
    return pd.Series(geo.arrondissement_of(places["lat"], places["lon"]),
                     index=places.index)


def net_flow(events, snapshots):
    """Returns minus rentals per day, by arrondissement (rows, labelled, in
    number order) and hour of day in Paris time (columns). Each hour is averaged over the
    days on which it was observed. Intervals longer than config.MAX_POLL_MINUTES are
    left out: a count spread over a gap cannot be placed in an hour. Negative
    means bikes drain away; positive means they pile up."""
    usable = events[events["minutes"] <= config.MAX_POLL_MINUTES]
    if usable.empty:
        return pd.DataFrame()
    area = _arrondissements(snapshots)
    net = (usable["returns"].astype(float) - usable["rentals"].astype(float))
    when = config.local(usable["t_end"])
    hour = when.dt.hour
    frame = pd.DataFrame({
        "area": usable["station_id"].map(area).fillna(geo.OUTSIDE).astype(int).values,
        "hour": hour.values,
        "net": net.values,
    })
    days = (pd.DataFrame({"hour": hour, "day": when.dt.date})
            .drop_duplicates().groupby("hour").size())
    summed = frame.groupby(["area", "hour"])["net"].sum().unstack("hour").fillna(0.0)
    per_day = summed / days.reindex(summed.columns).values
    order = sorted(per_day.index, key=lambda n: (n == geo.OUTSIDE, n))
    per_day = per_day.loc[order]
    per_day.index = [geo.label(n) for n in per_day.index]
    per_day.columns = [int(c) for c in per_day.columns]
    return per_day
