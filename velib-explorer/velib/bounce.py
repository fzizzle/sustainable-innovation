"""
Bounce-backs: a bike rented and the same type docked again at the same station
within a few minutes, a sign the rider found it broken.

Kaspi, Raviv & Tzur (2016, Omega 65, section 5.3) propose the signal as a round
trip of under two minutes; nobody appears to have tested it on station counts.
The feed has no bike ids, so a bounce here is inferred from counts: one poll
interval with exactly one rental of a type, then only quiet intervals, then one
return of that type. That cannot tell the same bike from a coincidence, which is
why stations are scored against a coincidence null rather than raw counts.

Limits, measured on Lyon 1-4 Oct 2026 before any label was read: network-wide,
pairs are no more common than coincidence predicts (6,087 two-minute pairs
against about 7,700 expected), and a rent and a return inside one poll cancel
out and are invisible. A signal can only be a per-station excess.

NOTHING IN THIS MODULE MAY READ disabled_bikes OR disabled_docks. Those are the
test set. test_bounce_is_label_blind enforces it.
"""

import pandas as pd

from velib import config

RENT_MECH = "rent_mechanical"
RENT_EBIKE = "rent_ebike"
RETURN_MECH = "return_mechanical"
RETURN_EBIKE = "return_ebike"
QUIET = "quiet"
OTHER = "other"

EVENT_COLUMNS = ("station_id", "city", "t_start", "t_end", "event")
PAIR_COLUMNS = ("station_id", "t_rent", "t_return", "bike_type", "minutes")

_RENT_TYPE = {RENT_MECH: "mechanical", RENT_EBIKE: "ebike"}
_RETURN_OF = {RENT_MECH: RETURN_MECH, RENT_EBIKE: RETURN_EBIKE}


def _one_city(frame, name):
    cities = set(frame["city"].dropna().unique())
    if len(cities) > 1:
        raise ValueError(
            f"{name} needs one city at a time, got {sorted(cities)}; "
            "station ids are not unique across cities")


def typed_events(snapshots):
    """One row per consecutive pair of polls per station, typed by what changed.

    An interval is OTHER unless it is clean (free docks move against bikes,
    capacity unchanged, renting at both ends), no longer than
    config.MAX_POLL_MINUTES, and both type counts are known at both ends. A clean
    interval is a single rental or return of one type, QUIET when nothing
    changed, and OTHER for anything else (a van, two riders at once).
    """
    if snapshots.empty:
        return pd.DataFrame(columns=list(EVENT_COLUMNS))
    _one_city(snapshots, "typed_events")

    frame = snapshots.sort_values(["station_id", "ts"]).copy()
    grouped = frame.groupby("station_id", sort=False)
    prev = {c: grouped[c].shift(1) for c in
            ("ts", "bikes", "docks_free", "capacity", "mechanical", "ebike",
             "is_renting")}

    minutes = (frame["ts"] - prev["ts"]).dt.total_seconds() / 60.0
    d_mech = (frame["mechanical"].astype("Float64")
              - prev["mechanical"].astype("Float64"))
    d_ebike = frame["ebike"].astype("Float64") - prev["ebike"].astype("Float64")
    conserved = ((frame["bikes"].astype("Float64") - prev["bikes"].astype("Float64"))
                 + (frame["docks_free"].astype("Float64")
                    - prev["docks_free"].astype("Float64"))) == 0
    clean = (conserved.fillna(False)
             & (frame["capacity"] == prev["capacity"]).fillna(False)
             & frame["is_renting"].fillna(False).astype(bool)
             & prev["is_renting"].fillna(False).astype(bool)
             & (minutes <= config.MAX_POLL_MINUTES).fillna(False)
             & d_mech.notna() & d_ebike.notna())

    m, e = d_mech.fillna(99), d_ebike.fillna(99)
    event = pd.Series(OTHER, index=frame.index, dtype="object")
    for name, mech, ebike in ((RENT_MECH, -1, 0), (RENT_EBIKE, 0, -1),
                              (RETURN_MECH, 1, 0), (RETURN_EBIKE, 0, 1),
                              (QUIET, 0, 0)):
        event = event.mask(clean & (m == mech) & (e == ebike), name)

    out = pd.DataFrame({
        "station_id": frame["station_id"], "city": frame["city"],
        "t_start": prev["ts"], "t_end": frame["ts"], "event": event,
    })
    out = out[out["t_start"].notna()]
    return out[list(EVENT_COLUMNS)].reset_index(drop=True)


def bounce_pairs(events, window_min):
    """One row per bounce: a rental, only QUIET intervals, then a return of the
    same type ending at most `window_min` minutes after the rental's poll."""
    rows = []
    if not events.empty:
        ordered = events.sort_values(["station_id", "t_end"])
        for station_id, group in ordered.groupby("station_id", sort=True):
            kinds = group["event"].tolist()
            ends = group["t_end"].tolist()
            for i, kind in enumerate(kinds):
                if kind not in _RETURN_OF:
                    continue
                for j in range(i + 1, len(kinds)):
                    minutes = (ends[j] - ends[i]).total_seconds() / 60.0
                    if minutes > window_min:
                        break
                    if kinds[j] == _RETURN_OF[kind]:
                        rows.append((station_id, ends[i], ends[j],
                                     _RENT_TYPE[kind], minutes))
                        break
                    if kinds[j] != QUIET:
                        break
    return pd.DataFrame(rows, columns=list(PAIR_COLUMNS))
