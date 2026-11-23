"""
Per-station, per-hour rental rates.

Two things make this harder than counting:

Censoring. You cannot observe a rental at a station with no bikes, so intervals
with an empty station are not evidence of low demand and must not count as
exposure. Ignoring this biases the rate downward exactly at the stations that run
dry — which are the ones the detector is trying to reason about.

Thin data. A week of two-minute polling still leaves most station-hours with a
handful of events, where one rental in six minutes reads as 10 per hour. Rates
are shrunk toward the network mean with a Gamma-Poisson prior: alpha is the
strength of that prior in units of hours of exposure.
"""

import pandas as pd

from velib.rentals import KIND_CLEAN

DEFAULT_ALPHA = 5.0

RATE_COLUMNS = ("city", "station_id", "hour", "rentals", "exposure_hours",
                "raw_rate", "rate")


BIKE_TYPES = ("mechanical", "ebike")
# K2: a station-hour's rate is read only while it holds at least this many bikes
# of the type, so one or two dead bikes cannot hold its demand down.
KASPI_MIN_BIKES = 3
NEIGHBOUR_RADIUS_M = 400.0


def _columns(bike_type):
    """(rentals column, bikes-at-start column) for a bike type, or for all."""
    if bike_type is None:
        return "rentals", "bikes_start"
    if bike_type not in BIKE_TYPES:
        raise ValueError(f"bike_type must be one of {BIKE_TYPES} or None")
    return f"rentals_{bike_type}", f"{bike_type}_start"


def _usable(events, min_bikes=1, bike_type=None):
    """Clean intervals during which the station had at least `min_bikes` bikes
    (of `bike_type`, if given) to rent, with `_rentals` holding the rentals
    that count."""
    if events.empty:
        return events.assign(_rentals=pd.Series(dtype=float))
    rented, held = _columns(bike_type)
    usable = events[(events["kind"] == KIND_CLEAN)
                    & (events[held].fillna(0) >= min_bikes)]
    return usable.assign(_rentals=usable[rented].fillna(0).astype(float))


def global_rate(events, min_bikes=1, bike_type=None):
    """Network-wide rentals per hour of usable exposure."""
    usable = _usable(events, min_bikes, bike_type)
    if usable.empty:
        return 0.0
    hours = usable["minutes"].sum() / 60.0
    if hours <= 0:
        return 0.0
    return float(usable["_rentals"].sum()) / hours


def _neighbour_prior(grouped, stations, radius_m, fallback, alpha):
    """Per row of `grouped`, the pooled rate of the other stations within
    `radius_m` in the same hour, itself shrunk toward `fallback` (the network
    mean) with the same weight `alpha`, so a neighbourhood seen for a minute
    cannot set a wild prior; `fallback` where no neighbour has exposure."""
    import numpy as np

    from velib.geo import metres

    where = (stations.drop_duplicates("station_id")
             .loc[lambda f: f["station_id"].isin(grouped["station_id"])])
    ids = where["station_id"].to_numpy()
    lat, lon = where["lat"].to_numpy(float), where["lon"].to_numpy(float)
    dist = metres(lat[:, None], lon[:, None], lat[None, :], lon[None, :])
    near = (dist <= radius_m) & ~np.eye(len(ids), dtype=bool)
    rows, cols = np.nonzero(near)
    pairs = pd.DataFrame({"station_id": ids[rows], "other": ids[cols]})

    pooled = (pairs.merge(
        grouped[["station_id", "hour", "rentals", "exposure_hours"]]
        .rename(columns={"station_id": "other"}), on="other")
        .groupby(["station_id", "hour"])[["rentals", "exposure_hours"]].sum())
    pooled = pooled[pooled["exposure_hours"] > 0]
    rate = ((pooled["rentals"] + alpha * fallback)
            / (pooled["exposure_hours"] + alpha)).rename("_prior")
    prior = grouped[["station_id", "hour"]].merge(
        rate.reset_index(), on=["station_id", "hour"], how="left")["_prior"]
    return pd.Series(prior.fillna(fallback).to_numpy(float), index=grouped.index)


def estimate_rates(events, alpha=DEFAULT_ALPHA, min_bikes=1, bike_type=None,
                   stations=None, radius_m=NEIGHBOUR_RADIUS_M):
    """
    Rentals per hour for each (city, station, hour-of-day).

    alpha is the prior weight in hours: the posterior mean is
    (rentals + alpha * prior) / (exposure_hours + alpha), so a station-hour with
    far less than alpha hours of exposure is dominated by the prior, and one
    with far more is dominated by its own data. The prior is the network mean,
    or, when `stations` (station_id, lat, lon) is given, the pooled rate of the
    other stations within `radius_m` in the same hour.

    min_bikes: exposure counts only while the station held at least this many
    bikes (of `bike_type`, when given: "mechanical" or "ebike"). At the default
    1 this is the censoring rule above. Raising it (K2) keeps a station's last,
    possibly broken, bikes from lowering its own rate.
    """
    usable = _usable(events, min_bikes, bike_type)
    if usable.empty:
        return pd.DataFrame(columns=list(RATE_COLUMNS))

    working = usable.assign(hour=usable["t_start"].dt.hour)
    # station_id is unique only within a city: 225 ids collide between Paris
    # and Lyon, so grouping on it alone would merge two different stations.
    grouped = working.groupby(["city", "station_id", "hour"], as_index=False).agg(
        rentals=("_rentals", "sum"),
        minutes=("minutes", "sum"),
    )
    grouped["exposure_hours"] = grouped["minutes"] / 60.0
    grouped["raw_rate"] = grouped["rentals"] / grouped["exposure_hours"].replace(0, pd.NA)
    grouped["raw_rate"] = grouped["raw_rate"].fillna(0.0).astype(float)

    mean_rate = global_rate(events, min_bikes, bike_type)
    if alpha > 0:
        prior = (mean_rate if stations is None
                 else _neighbour_prior(grouped, stations, radius_m, mean_rate, alpha))
        grouped["rate"] = ((grouped["rentals"] + alpha * prior)
                           / (grouped["exposure_hours"] + alpha))
    else:
        grouped["rate"] = grouped["raw_rate"]
    grouped["rate"] = grouped["rate"].astype(float)
    return grouped[list(RATE_COLUMNS)]


def kaspi_rates(events, snapshots, bike_type=None, alpha=DEFAULT_ALPHA):
    """The K2 setting as a scorer lookup: exposure only while the station holds
    KASPI_MIN_BIKES of the type, shrunk toward neighbours within 400 m."""
    stations = snapshots[["station_id", "lat", "lon"]].drop_duplicates("station_id")
    return rate_lookup(estimate_rates(
        events, alpha=alpha, min_bikes=KASPI_MIN_BIKES, bike_type=bike_type,
        stations=stations))


def rate_lookup(rates):
    """
    {(station_id, hour): rate} for the scorer.

    Single-city by contract. station_id is unique only within a city (225 ids are
    shared between Paris and Lyon), so a two-city table would silently collapse
    two different stations onto one key. Raise rather than return a wrong answer.
    """
    if rates.empty:
        return {}
    cities = set(rates["city"].unique())
    if len(cities) > 1:
        raise ValueError(
            f"rate_lookup needs one city at a time, got {sorted(cities)}; "
            "station ids are not unique across cities")
    return {(row.station_id, int(row.hour)): float(row.rate)
            for row in rates.itertuples()}
