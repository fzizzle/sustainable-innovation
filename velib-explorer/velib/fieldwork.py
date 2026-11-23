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
    "fault_found", "fault_type", "shown_available",
    "wheel_damage_front", "wheel_damage_rear", "photo_link",
)
# What the walker writes in fault_type, bike by bike (K1). shown_available is
# whether the app counted that bike as available: a broken bike it still showed
# is the blind spot neither Lyon's label nor the dock gap can see.
FAULT_TYPES = ("flat tyre", "broken chain", "saddle missing", "saddle reversed",
               "dead battery", "broken dock", "other")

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


def build_walk(ranked, n_top=10, n_control=10, seed=None, walk="", extra=None,
               n_extra=None):
    """
    Return (sheet, key).

    sheet: blind, shuffled, ready to print and carry.
    key:   which walk_id was ranked and which was a control, plus the pre-walk
           scores. Do not open until the results are entered.

    `ranked` arrives already in round order, with an optional boolean `flagged`
    column (defaulting to False if absent). Controls are drawn only from rows
    after the top group that are not out of service.

    extra: {group name: ordered frame}, e.g. the stations ranked by staleness
    or by the floor signal (K1). Each group takes its first `n_extra` stations
    (default `n_top`) not already chosen by the round or an earlier group, and
    controls are drawn from what is left. The sheet never shows the group.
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

    chosen = set(top["station_id"])
    # Kaspi groups test what the gap round misses: never a flagged station.
    on_round = set(ordered.loc[ordered["flagged"], "station_id"])
    groups = [top]
    for name, frame in (extra or {}).items():
        picks = frame[~frame["station_id"].isin(chosen | on_round)]
        if "flags" in picks.columns:
            picks = picks[~detect.is_out_of_service(picks)]
        picks = picks.head(n_top if n_extra is None else n_extra)
        picks = picks.reset_index(drop=True).assign(
            group=name, rank=range(1, len(picks) + 1))
        if "flagged" not in picks.columns:
            picks["flagged"] = False
        chosen |= set(picks["station_id"])
        groups.append(picks)

    remainder = ordered.iloc[len(top):]
    remainder = remainder[~remainder["station_id"].isin(chosen)]
    if "flags" in remainder.columns:
        remainder = remainder[~detect.is_out_of_service(remainder)]
    take = min(n_control, len(remainder))
    control = remainder.iloc[:0] if take <= 0 else remainder.sample(n=take, random_state=seed)
    control = control.assign(group="control", rank=pd.NA)

    combined = pd.concat([g.reindex(columns=list(top.columns)) for g in groups]
                         + [control], ignore_index=True)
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
    for column in SHEET_COLUMNS[6:]:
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

    has_shown = "shown_available" in results.columns
    res_cols = ["walk_id", "fault_found"] + (
        ["station_code"] if has_station_check else []
    ) + (["shown_available"] if has_shown else [])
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
    merged["_shown"] = ([_parse_verdict(v) for v in merged["shown_available"]]
                        if has_shown else None)
    merged["_blind"] = ((merged["_verdict"] == 1.0) & (merged["_shown"] == 1.0)
                        if has_shown else False)
    visited = merged[merged["_verdict"].notna()]
    per_station = visited.groupby("walk_id", sort=False).agg(
        group=("_key_group", "first"),
        verdict=("_verdict", "max"),
    )

    top = per_station[per_station["group"] == "top"]["verdict"]
    control = per_station[per_station["group"] == "control"]["verdict"]
    top_rate = float(top.mean()) if len(top) else float("nan")
    control_rate = float(control.mean()) if len(control) else float("nan")

    blind = merged.groupby("_key_group")["_blind"].sum() if has_shown else None
    groups = {}
    for name in dict.fromkeys(key_frame["_key_group"]):
        verdicts = per_station[per_station["group"] == name]["verdict"]
        rate = float(verdicts.mean()) if len(verdicts) else float("nan")
        lift = (rate / control_rate if control_rate and not pd.isna(control_rate)
                else float("nan"))
        groups[name] = {
            "n": int(len(verdicts)), "hit_rate": rate, "lift": lift,
            "blind_spot": int(blind.get(name, 0)) if has_shown else 0,
        }
    return {
        "n_top": int(len(top)),
        "n_control": int(len(control)),
        "top_hit_rate": top_rate,
        "control_hit_rate": control_rate,
        "difference": top_rate - control_rate,
        "groups": groups,
        # Broken bikes (rows, not stations) that the app still showed as
        # available; None when the sheet has no shown_available column.
        "blind_spot": int(merged["_blind"].sum()) if has_shown else None,
    }
