"""
Metric definitions, identical across sources.

full_proxy (bikes >= capacity) is the only full-ness measure valid for
cross-source comparison: neither the 2020-21 archive nor the Kaggle set publishes
a free-dock count. full_exact is more accurate but exists only for the live log.
"""

import pandas as pd

from velib import config

FLAG_COLUMNS = ("valid", "empty", "full_proxy", "full_exact", "dock_gap")


def add_flags(df):
    """Add the boolean metric columns and dock_gap. Does not mutate the input."""
    out = df.copy()
    capacity = out["capacity"].astype("Int32")
    bikes = out["bikes"].astype("Int32")
    docks = out["docks_free"].astype("Int32")
    operative = out["operative"].astype("boolean").fillna(False)

    valid = operative & capacity.notna() & (capacity > 0)
    out["valid"] = valid.fillna(False).astype(bool)
    out["empty"] = (valid & (bikes == 0)).fillna(False).astype(bool)
    out["full_proxy"] = (valid & (bikes >= capacity)).fillna(False).astype(bool)
    out["full_exact"] = (valid & docks.notna() & (docks == 0)).fillna(False).astype(bool)
    out["dock_gap"] = capacity - bikes - docks
    return out


def _rates(group):
    obs = int(group["valid"].sum())
    if obs == 0:
        return pd.Series({"obs": 0, "empty_pct": float("nan"),
                          "full_pct": float("nan")})
    return pd.Series({
        "obs": obs,
        "empty_pct": group["empty"].sum() / obs * 100,
        "full_pct": group["full_proxy"].sum() / obs * 100,
    })


def overall_rates(df):
    """Whole-frame rates as plain floats, for headline numbers."""
    valid = df[df["valid"]]
    obs = len(valid)
    if obs == 0:
        return {"obs": 0, "empty_pct": float("nan"), "full_pct": float("nan"),
                "either_pct": float("nan")}
    empty = valid["empty"]
    full = valid["full_proxy"]
    return {
        "obs": obs,
        "empty_pct": empty.sum() / obs * 100,
        "full_pct": full.sum() / obs * 100,
        "either_pct": (empty | full).sum() / obs * 100,
    }


def by_hour(df):
    """Rates by hour of day in Paris time. Index is the hour 0-23."""
    valid = df[df["valid"]]
    grouped = valid.groupby(config.local(valid["ts"]).dt.hour.rename("ts"))[
        ["valid", "empty", "full_proxy"]].apply(_rates)
    grouped.index.name = "hour"
    return grouped


def by_timestamp(df):
    """Rates per observation timestamp, for the calendar timeline."""
    valid = df[df["valid"]]
    grouped = valid.groupby("ts")[["valid", "empty", "full_proxy"]].apply(_rates)
    return grouped.reset_index()


def station_ranking(df, min_obs=1000):
    """
    One row per station, worst first.

    bad_pct is empty_pct + full_pct. The two are mutually exclusive for a station
    with capacity > 0, so the sum is the share of time the station was unusable in
    one direction or the other.
    """
    valid = df[df["valid"]]
    grouped = valid.groupby("station_key").agg(
        station_name=("station_name", "first"),
        lat=("lat", "first"),
        lon=("lon", "first"),
        capacity=("capacity", "median"),
        obs=("valid", "size"),
        empty_n=("empty", "sum"),
        full_n=("full_proxy", "sum"),
    ).reset_index()
    grouped = grouped[grouped["obs"] >= min_obs].copy()
    grouped["empty_pct"] = grouped["empty_n"] / grouped["obs"] * 100
    grouped["full_pct"] = grouped["full_n"] / grouped["obs"] * 100
    grouped["bad_pct"] = grouped["empty_pct"] + grouped["full_pct"]
    grouped = grouped.drop(columns=["empty_n", "full_n"])
    return grouped.sort_values("bad_pct", ascending=False).reset_index(drop=True)
