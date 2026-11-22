"""
Turn a ranking into a blind field test.

Paris publishes no disabled counts, so the only ground truth is someone walking
to a station and trying to rent the bikes. The test is the top N ranked stations
against N random controls, and it is worth nothing unless the walker cannot tell
them apart: knowing which station is "supposed" to be broken changes how hard you
look. So the sheet carries no scores and is shuffled, and the mapping lives in a
key file that stays shut until the results are typed up.
"""

import re

import numpy as np
import pandas as pd

from velib import detect

# The columns of the shared sheet named in the project notes, plus what a walker
# needs to find the station. Deliberately no score, gap, group or flagged mark.
SHEET_COLUMNS = (
    "walk", "walk_id", "station_code", "station_name", "lat", "lon",
    "time", "bike_number", "type", "saddle_reversed", "rentable",
    "fault_found", "wheel_damage_front", "wheel_damage_rear", "photo_link",
)

KEY_COLUMNS = (
    "walk", "walk_id", "station_id", "station_name", "group", "flagged", "rank",
    "score", "gap", "staleness", "idle_minutes",
)

_FAULT_TRUE = frozenset({"1", "1.0", "yes", "y", "true", "oui"})
_FAULT_FALSE = frozenset({"0", "0.0", "no", "n", "false", "non"})


def _strip_bom_columns(frame):
    return frame.rename(
        columns=lambda col: col.lstrip("\ufeff") if isinstance(col, str) else col
    )


_INT_FLOAT_RE = re.compile(r"^([0-9]+)\.0+$")


def _norm_id(value):
    if pd.isna(value):
        return ""
    if isinstance(value, (float, np.floating)) and float(value).is_integer():
        return str(int(value))
    text = str(value).strip()
    match = _INT_FLOAT_RE.match(text)
    return match.group(1) if match else text


def _non_blank_strings(series):
    return {
        str(value).strip()
        for value in series.dropna()
        if str(value).strip() != ""
    }


def _parse_verdict(value):
    if pd.isna(value):
        return None
    text = str(value).strip().lower()
    if not text:
        return None
    if text in _FAULT_TRUE:
        return 1.0
    if text in _FAULT_FALSE:
        return 0.0
    raise ValueError(
        f"Unreadable fault_found value {value!r}; expected 1, 0, yes, no, "
        "true, false, oui, non, or blank."
    )


def build_walk(ranked, n_top=10, n_control=10, seed=None, walk=""):
    """
    Return (sheet, key).

    sheet: blind, shuffled, ready to print and carry.
    key:   which walk_id was ranked and which was a control, plus the pre-walk
           scores. Do not open until the results are entered.

    `ranked` arrives already in round order, with an optional boolean `flagged`
    column (defaulting to False if absent). Controls are drawn only from rows
    after the top group that are not out of service.
    """
    if ranked.empty:
        return (pd.DataFrame(columns=list(SHEET_COLUMNS)),
                pd.DataFrame(columns=list(KEY_COLUMNS)))

    ordered = ranked.reset_index(drop=True)
    if "flagged" in ordered.columns:
        ordered = ordered.assign(flagged=ordered["flagged"].fillna(False).astype(bool))
    else:
        ordered = ordered.assign(flagged=False)

    top = ordered.head(n_top).assign(
        group="top", rank=range(1, min(n_top, len(ordered)) + 1)
    )

    remainder = ordered.iloc[len(top):]
    if "flags" in remainder.columns:
        remainder = remainder[~detect.is_out_of_service(remainder)]
    take = min(n_control, len(remainder))
    control = remainder.iloc[:0] if take <= 0 else remainder.sample(n=take, random_state=seed)
    control = control.assign(group="control", rank=pd.NA)

    combined = pd.concat([top, control], ignore_index=True)
    rng = np.random.default_rng(seed)
    combined = combined.iloc[rng.permutation(len(combined))].reset_index(drop=True)
    combined["walk_id"] = [f"W{i + 1:02d}" for i in range(len(combined))]
    combined["walk"] = str(walk)

    sheet = pd.DataFrame({
        "walk": combined["walk"],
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

    key = combined[list(KEY_COLUMNS)].copy()
    return sheet, key


def score_walk(results, key):
    """
    Hit rate at ranked stations against controls.

    results needs walk_id and fault_found (1/0/yes/no/true/false/oui/non, blank
    if not visited). A station nobody reached is dropped, not counted as
    fault-free. Several rows for one walk_id collapse to a single visit, scored
    as the max.
    """
    results = _strip_bom_columns(results)
    key = _strip_bom_columns(key)

    missing_results = [c for c in ("walk_id", "fault_found") if c not in results.columns]
    if missing_results:
        raise ValueError(
            f"Field sheet is missing required column(s): {', '.join(missing_results)}."
        )
    missing_key = [c for c in ("walk_id", "group") if c not in key.columns]
    if missing_key:
        raise ValueError(
            f"Key is missing required column(s): {', '.join(missing_key)}."
        )

    if "walk" in results.columns and "walk" in key.columns:
        result_walks = _non_blank_strings(results["walk"])
        key_walks = _non_blank_strings(key["walk"])
        if result_walks and key_walks and (
            len(result_walks) > 1 or len(key_walks) > 1 or result_walks != key_walks
        ):
            raise ValueError(
                f"Field sheet walk ({', '.join(sorted(result_walks))}) does not "
                f"match the key walk ({', '.join(sorted(key_walks))})."
            )

    has_station_check = (
        "station_code" in results.columns and "station_id" in key.columns
    )
    key_frame = pd.DataFrame({
        "walk_id": key["walk_id"].map(_norm_id),
        "_key_group": key["group"].fillna("").astype(str).str.strip(),
    })
    if has_station_check:
        key_frame["_key_station_id"] = key["station_id"]
    if key_frame["walk_id"].duplicated().any():
        raise ValueError("Key contains duplicate walk_id values.")

    res_cols = ["walk_id", "fault_found"] + (
        ["station_code"] if has_station_check else []
    )
    narrow_results = results[res_cols].copy()
    narrow_results["walk_id"] = narrow_results["walk_id"].map(_norm_id)

    unknown = sorted(set(narrow_results["walk_id"]) - set(key_frame["walk_id"]))
    if unknown:
        labels = ", ".join(u or "<blank>" for u in unknown)
        raise ValueError(f"Field sheet has walk_id(s) not in the key: {labels}.")

    merged = narrow_results.merge(key_frame, on="walk_id", how="inner")

    if has_station_check:
        matched_walk_ids = set()
        for walk_id, raw_code, raw_expected in zip(
            merged["walk_id"], merged["station_code"], merged["_key_station_id"]
        ):
            code = _norm_id(raw_code)
            expected = _norm_id(raw_expected)
            if not code:
                continue
            if code != expected:
                raise ValueError(
                    f"Field sheet station {code!r} for {walk_id} does not "
                    f"match the key ({expected!r})."
                )
            matched_walk_ids.add(walk_id)
        missing_codes = sorted(set(merged["walk_id"]) - matched_walk_ids)
        if missing_codes:
            raise ValueError(
                "Field sheet is missing station_code for walk_id(s): "
                f"{', '.join(missing_codes)}."
            )

    merged["_verdict"] = [_parse_verdict(v) for v in merged["fault_found"]]
    visited = merged[merged["_verdict"].notna()]
    per_station = visited.groupby("walk_id", sort=False).agg(
        group=("_key_group", "first"),
        verdict=("_verdict", "max"),
    )

    top = per_station[per_station["group"] == "top"]["verdict"]
    control = per_station[per_station["group"] == "control"]["verdict"]
    top_rate = float(top.mean()) if len(top) else float("nan")
    control_rate = float(control.mean()) if len(control) else float("nan")
    return {
        "n_top": int(len(top)),
        "n_control": int(len(control)),
        "top_hit_rate": top_rate,
        "control_hit_rate": control_rate,
        "difference": top_rate - control_rate,
    }
