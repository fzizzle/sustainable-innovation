"""
Turn a ranking into a blind field test.

Paris publishes no disabled counts, so the only ground truth is someone walking
to a station and trying to rent the bikes. The test is the top N ranked stations
against N random controls, and it is worth nothing unless the walker cannot tell
them apart: knowing which station is "supposed" to be broken changes how hard you
look. So the sheet carries no scores and is shuffled, and the mapping lives in a
key file that stays shut until the results are typed up.
"""

import numpy as np
import pandas as pd

# The columns of the shared sheet named in the project notes, plus what a walker
# needs to find the station. Deliberately no score, gap or group.
SHEET_COLUMNS = (
    "walk_id", "station_code", "station_name", "lat", "lon",
    "time", "bike_number", "type", "saddle_reversed", "rentable",
    "fault_found", "wheel_damage_front", "wheel_damage_rear", "photo_link",
)

KEY_COLUMNS = ("walk_id", "station_id", "station_name", "group", "rank",
               "score", "gap", "staleness", "idle_minutes")


def build_walk(ranked, n_top=10, n_control=10, seed=None):
    """
    Return (sheet, key).

    sheet: blind, shuffled, ready to print and carry.
    key:   which walk_id was ranked and which was a control, plus the pre-walk
           scores. Do not open until the results are entered.
    """
    if ranked.empty:
        return (pd.DataFrame(columns=list(SHEET_COLUMNS)),
                pd.DataFrame(columns=list(KEY_COLUMNS)))

    # Already worst first (detect.rank_stations); re-sorting on score would put
    # the out-of-service stations it demotes back on the round.
    ordered = ranked.reset_index(drop=True)
    top = ordered.head(n_top).assign(group="top", rank=range(1, min(n_top, len(ordered)) + 1))

    remainder = ordered.iloc[len(top):]
    take = min(n_control, len(remainder))
    control = remainder.iloc[:0] if take <= 0 else remainder.sample(n=take, random_state=seed)
    control = control.assign(group="control", rank=pd.NA)

    combined = pd.concat([top, control], ignore_index=True)
    rng = np.random.default_rng(seed)
    combined = combined.iloc[rng.permutation(len(combined))].reset_index(drop=True)
    combined["walk_id"] = [f"W{i + 1:02d}" for i in range(len(combined))]

    sheet = pd.DataFrame({
        "walk_id": combined["walk_id"],
        "station_code": combined["station_id"],
        "station_name": combined["station_name"],
        "lat": combined["lat"],
        "lon": combined["lon"],
    })
    for column in ("time", "bike_number", "type", "saddle_reversed", "rentable",
                   "fault_found", "wheel_damage_front", "wheel_damage_rear",
                   "photo_link"):
        sheet[column] = ""
    sheet = sheet[list(SHEET_COLUMNS)]

    key = combined[["walk_id", "station_id", "station_name", "group", "rank",
                    "score", "gap", "staleness", "idle_minutes"]].copy()
    return sheet, key[list(KEY_COLUMNS)]


def score_walk(results, key):
    """
    Hit rate at ranked stations against controls.

    results needs walk_id and fault_found (1/0, blank if not visited). A station
    nobody reached is dropped, not counted as fault-free.
    """
    merged = results.merge(key[["walk_id", "group"]], on="walk_id", how="inner")
    merged = merged[merged["fault_found"].notna()]
    merged["fault_found"] = merged["fault_found"].astype(float)

    top = merged[merged["group"] == "top"]["fault_found"]
    control = merged[merged["group"] == "control"]["fault_found"]
    top_rate = float(top.mean()) if len(top) else float("nan")
    control_rate = float(control.mean()) if len(control) else float("nan")
    return {
        "n_top": int(len(top)),
        "n_control": int(len(control)),
        "top_hit_rate": top_rate,
        "control_hit_rate": control_rate,
        "difference": top_rate - control_rate,
    }
