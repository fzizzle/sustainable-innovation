"""
Turn consecutive station snapshots into rental events and exposure windows.

The inference is deliberately conservative. A user taking a bike moves bikes down
by one and docks up by one; anything else — a rebalancing van, a capacity change,
a dock going out of service, a station that stopped renting — is marked ambiguous
and contributes no exposure. Counting an ambiguous interval as 'no rental' would
manufacture exactly the evidence the detector looks for.

One thing this deliberately does NOT do: gate on last_reported. That field is a
per-station hardware heartbeat, not a data-freshness marker, and it lags badly —
measured over a 12-minute probe it advanced for 0-3 stations per minute while the
bike counts changed for 165-319 Paris and 84-133 Lyon stations. The availability
numbers are genuinely live at minute resolution; gating on the heartbeat would
throw nearly all of them away. require_fresh exists for a feed that truly
freezes, and defaults off.
"""

import pandas as pd

from velib import config

KIND_CLEAN = "clean"
KIND_AMBIGUOUS = "ambiguous"
KIND_STALE = "stale"

EVENT_COLUMNS = (
    "station_id", "city", "t_start", "t_end", "minutes",
    "rentals", "returns", "kind",
    "bikes_start", "mechanical_start", "ebike_start",
    "rentals_mechanical", "rentals_ebike",
)


def infer_events(snapshots, require_fresh=False):
    """
    One row per consecutive pair of snapshots per station.

    require_fresh: when True, a pair whose last_reported did not advance is marked
    stale. Defaults OFF, because last_reported is a heartbeat rather than a
    freshness marker and turning this on discards nearly every usable interval.
    Turn it on only for a feed you have shown to be genuinely frozen.
    """
    if snapshots.empty:
        return pd.DataFrame(columns=list(EVENT_COLUMNS))

    frame = snapshots.sort_values(["city", "station_id", "ts"]).copy()
    grouped = frame.groupby(["city", "station_id"], sort=False)

    previous = {column: grouped[column].shift(1) for column in
                ("ts", "bikes", "docks_free", "capacity", "mechanical", "ebike",
                 "last_reported", "is_renting")}

    out = pd.DataFrame({
        "station_id": frame["station_id"],
        "city": frame["city"],
        "t_start": previous["ts"],
        "t_end": frame["ts"],
        "bikes_start": previous["bikes"],
        "mechanical_start": previous["mechanical"],
        "ebike_start": previous["ebike"],
    })
    out["minutes"] = (out["t_end"] - out["t_start"]).dt.total_seconds() / 60.0

    delta_bikes = frame["bikes"] - previous["bikes"]
    delta_docks = frame["docks_free"] - previous["docks_free"]
    capacity_changed = frame["capacity"] != previous["capacity"]
    stopped_renting = ~(frame["is_renting"].astype(bool)
                        & previous["is_renting"].astype(bool))

    # A user swap conserves total docks: one fewer bike is one more free dock.
    conserved = (delta_bikes + delta_docks) == 0

    out["rentals"] = (-delta_bikes).clip(lower=0)
    out["returns"] = delta_bikes.clip(lower=0)
    # Per type, for rates that keep mechanical and electric demand apart (K2).
    out["rentals_mechanical"] = (previous["mechanical"] - frame["mechanical"]).clip(lower=0)
    out["rentals_ebike"] = (previous["ebike"] - frame["ebike"]).clip(lower=0)

    kind = pd.Series(KIND_CLEAN, index=frame.index, dtype="object")
    kind = kind.mask(~conserved | capacity_changed | stopped_renting, KIND_AMBIGUOUS)
    if require_fresh:
        unchanged = frame["last_reported"] == previous["last_reported"]
        both_known = frame["last_reported"].notna() & previous["last_reported"].notna()
        kind = kind.mask(both_known & unchanged & (kind == KIND_CLEAN), KIND_STALE)
    out["kind"] = kind

    # An ambiguous interval teaches us nothing about demand.
    out.loc[out["kind"] != KIND_CLEAN,
            ["rentals", "returns", "rentals_mechanical", "rentals_ebike"]] = 0

    out = out[out["t_start"].notna()]
    for column in ("rentals", "returns", "bikes_start", "mechanical_start",
                   "ebike_start", "rentals_mechanical", "rentals_ebike"):
        out[column] = out[column].astype("Int32")
    return out[list(EVENT_COLUMNS)].reset_index(drop=True)


DAY_COLUMNS = ("day_rentals", "day_since")


def rentals_on_day(events, as_of):
    """
    Rentals seen per station on as_of's day in Paris, up to as_of.

    Indexed by station_id. day_rentals sums the inferred rentals of the intervals
    that ended that day; day_since is when that day's watching began for the
    station (never before midnight). A station with no interval that day is
    absent rather than zero: nothing seen is not the same as nothing rented.

    This is a floor, not a count of trips. It only sees what a poll about once a
    minute can: a rental and a return inside the same minute cancel out,
    ambiguous intervals (a van, a capacity change) contribute nothing, and
    nothing is counted while the collector was not running.
    """
    empty = pd.DataFrame(columns=list(DAY_COLUMNS),
                         index=pd.Index([], name="station_id"))
    if events.empty:
        return empty
    as_of = pd.Timestamp(as_of)
    midnight = config.day_start(as_of)
    today = events[(events["t_end"] > midnight) & (events["t_end"] <= as_of)]
    if today.empty:
        return empty
    grouped = today.groupby("station_id")
    return pd.DataFrame({
        "day_rentals": grouped["rentals"].sum().astype(int),
        "day_since": grouped["t_start"].min().clip(lower=midnight),
    })
