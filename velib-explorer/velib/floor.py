"""
The floor: bikes a station keeps falling to and stopping at.

Kaspi, Raviv & Tzur (2016, Omega 65) update each bike's chance of being
unusable every time a rental passes it over. That needs bike ids; the open feed
has only counts. The nearest thing counts can show is a floor: a station whose
count of one bike type keeps falling to the same small number m (1-3) and
stopping there while renters keep arriving. If people come for bikes and leave
the last two behind, those two are probably broken.

Per station and type, over the look-back:
  m       the lowest count reached, if the station arrived at it at least twice
          (a station that empties has no floor: every bike was rentable);
  t       minutes of clean intervals that started at m with no rental of the type;
  mu*t    the renters expected in that time, from the station-hour rate;
  P       the Bayes posterior that a floor bike is unusable given no rental,
          prior / (prior + (1 - prior) * exp(-mu*t));
  expected_unusable = sum over types of m * P.

E-bikes are scored apart: a flat battery is unusable, yet the feed may still
count the bike as available. That is the blind spot Lyon's label cannot see.

NOTHING IN THIS MODULE MAY READ disabled_bikes OR disabled_docks. Those are the
test set. test_floor_is_label_blind enforces it.
"""

import math

import pandas as pd

from velib import config
from velib.detect import RateTable
from velib.rentals import KIND_CLEAN

BIKE_TYPES = ("mechanical", "ebike")
DEFAULT_LOOKBACK = pd.Timedelta(hours=24)
DEFAULT_MAX_FLOOR = 3
# Kaspi et al.'s prior that a bike is unusable.
DEFAULT_PRIOR = 0.01


def _columns():
    cols = []
    for kind in BIKE_TYPES:
        cols += [f"floor_{kind}", f"floor_minutes_{kind}",
                 f"expected_renters_{kind}", f"p_unusable_{kind}"]
    return cols + ["expected_unusable"]


COLUMNS = tuple(_columns())


def _one_type(group, kind, table, max_floor, prior):
    """(m, minutes, expected renters, P) for one station's events and type."""
    held = group[f"{kind}_start"]
    if held.isna().all():
        return 0, 0.0, 0.0, 0.0
    held = held.fillna(-1).astype(int)
    known = held[held >= 0]
    m = int(known.min()) if not known.empty else 0
    if not 1 <= m <= max_floor:
        return 0, 0.0, 0.0, 0.0
    at = (held == m).to_numpy()
    arrivals = int(at[0]) + int(((at[1:]) & ~at[:-1]).sum())
    if arrivals < 2:
        return 0, 0.0, 0.0, 0.0
    still = group[(held == m) & (group["kind"] == KIND_CLEAN)
                  & (group[f"rentals_{kind}"].fillna(0) == 0)
                  & (group["minutes"] <= config.MAX_POLL_MINUTES)]
    minutes = float(still["minutes"].sum())
    station = group["station_id"].iloc[0]
    renters = sum(table.resolve(station, h) * mins / 60.0
                  for h, mins in zip(still["t_start"].dt.hour, still["minutes"]))
    p = prior / (prior + (1.0 - prior) * math.exp(-renters))
    return m, minutes, float(renters), float(p)


def floor_scores(events, as_of, rates_by_type, lookback=DEFAULT_LOOKBACK,
                 max_floor=DEFAULT_MAX_FLOOR, prior=DEFAULT_PRIOR):
    """
    One row per station seen in the look-back, worst first, indexed by
    station_id; columns COLUMNS. Ties go by ascending station_id.

    events: rentals.infer_events output, one city. rates_by_type:
    {"mechanical": lookup, "ebike": lookup}, each {(station_id, hour): rate}
    as demand.rate_lookup returns (or a RateTable). Only intervals ending in
    (as_of - lookback, as_of] are read.
    """
    empty = pd.DataFrame(columns=list(COLUMNS),
                         index=pd.Index([], name="station_id"))
    if events.empty:
        return empty
    if "city" in events.columns and events["city"].nunique() > 1:
        raise ValueError("floor_scores needs one city at a time; "
                         "station ids are not unique across cities")
    as_of = pd.Timestamp(as_of)
    window = events[(events["t_end"] > as_of - lookback) & (events["t_end"] <= as_of)]
    if window.empty:
        return empty
    tables = {kind: (rates_by_type.get(kind, {})
                     if isinstance(rates_by_type.get(kind), RateTable)
                     else RateTable(rates_by_type.get(kind, {})))
              for kind in BIKE_TYPES}

    rows = {}
    for station, group in window.sort_values("t_start").groupby("station_id", sort=True):
        row, total = {}, 0.0
        for kind in BIKE_TYPES:
            m, minutes, renters, p = _one_type(group, kind, tables[kind],
                                               max_floor, prior)
            row.update({f"floor_{kind}": m, f"floor_minutes_{kind}": minutes,
                        f"expected_renters_{kind}": renters, f"p_unusable_{kind}": p})
            total += m * p
        row["expected_unusable"] = total
        rows[station] = row
    out = pd.DataFrame.from_dict(rows, orient="index")[list(COLUMNS)]
    out.index.name = "station_id"
    for kind in BIKE_TYPES:
        out[f"floor_{kind}"] = out[f"floor_{kind}"].astype(int)
    return (out.sort_index(kind="stable")
            .sort_values("expected_unusable", ascending=False, kind="stable"))
