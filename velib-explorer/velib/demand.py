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


def _usable(events):
    """Clean intervals during which the station actually had a bike to rent."""
    if events.empty:
        return events
    return events[(events["kind"] == KIND_CLEAN)
                  & (events["bikes_start"].fillna(0) > 0)]


def global_rate(events):
    """Network-wide rentals per hour of usable exposure."""
    usable = _usable(events)
    if usable.empty:
        return 0.0
    hours = usable["minutes"].sum() / 60.0
    if hours <= 0:
        return 0.0
    return float(usable["rentals"].sum()) / hours


def estimate_rates(events, alpha=DEFAULT_ALPHA):
    """
    Rentals per hour for each (city, station, hour-of-day).

    alpha is the prior weight in hours: the posterior mean is
    (rentals + alpha * global) / (exposure_hours + alpha), so a station-hour with
    far less than alpha hours of exposure is dominated by the network mean, and
    one with far more is dominated by its own data.
    """
    usable = _usable(events)
    if usable.empty:
        return pd.DataFrame(columns=list(RATE_COLUMNS))

    working = usable.assign(hour=usable["t_start"].dt.hour)
    # station_id is unique only within a city: 225 ids collide between Paris
    # and Lyon, so grouping on it alone would merge two different stations.
    grouped = working.groupby(["city", "station_id", "hour"], as_index=False).agg(
        rentals=("rentals", "sum"),
        minutes=("minutes", "sum"),
    )
    grouped["exposure_hours"] = grouped["minutes"] / 60.0
    grouped["raw_rate"] = grouped["rentals"] / grouped["exposure_hours"].replace(0, pd.NA)
    grouped["raw_rate"] = grouped["raw_rate"].fillna(0.0).astype(float)

    mean_rate = global_rate(events)
    if alpha > 0:
        grouped["rate"] = ((grouped["rentals"] + alpha * mean_rate)
                           / (grouped["exposure_hours"] + alpha))
    else:
        grouped["rate"] = grouped["raw_rate"]
    grouped["rate"] = grouped["rate"].astype(float)
    return grouped[list(RATE_COLUMNS)]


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
