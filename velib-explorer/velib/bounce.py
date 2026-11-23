"""
Bounce-backs: a bike rented and the same type docked again at the same station
within a few minutes, a sign the rider found it broken.

Kaspi, Raviv & Tzur (2016, Omega 65, section 5.3) propose the signal as a round
trip of under two minutes; nobody appears to have tested it on station counts.
The feed has no bike ids, so a bounce here is inferred from counts: one poll
interval with exactly one rental of a type, then only quiet intervals, then one
return of that type. That cannot tell the same bike from a coincidence, which is
why stations are scored against a coincidence null rather than raw counts.

Limits, measured on Lyon 1-4 Oct 2026 before any label was read: a crude
coincidence estimate puts pairs at about 7,700 within two minutes and 18,000
within five; 9,676 and 13,846 were seen. So there is no clear network-wide
excess, and a rent and a return inside one poll cancel out and are invisible.
A signal can only be a per-station excess, scored against a calibrated null.

NOTHING IN THIS MODULE MAY READ disabled_bikes OR disabled_docks. Those are the
test set. test_bounce_is_label_blind enforces it.
"""

import math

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

# Polls drift a few microseconds to seconds off the minute; without slack a
# 2-minute window silently drops the return two polls after a rental.
WINDOW_SLACK_MIN = 0.25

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
    same type ending at most `window_min` minutes after the rental's poll
    (plus WINDOW_SLACK_MIN, so a 2-minute window means two polls)."""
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
                    if minutes > window_min + WINDOW_SLACK_MIN:
                        break
                    if kinds[j] == _RETURN_OF[kind]:
                        rows.append((station_id, ends[i], ends[j],
                                     _RENT_TYPE[kind], minutes))
                        break
                    if kinds[j] != QUIET:
                        break
    return pd.DataFrame(rows, columns=list(PAIR_COLUMNS))


SCORE_COLUMNS = ("rentals", "bounces", "expected", "excess", "p_value")
DEFAULT_WINDOW_MIN = 2.0
DEFAULT_LOOKBACK = pd.Timedelta(hours=24)
# Prior weight in hours of exposure, as demand.DEFAULT_ALPHA.
DEFAULT_ALPHA_HOURS = 5.0


def _poisson_sf(k, mu):
    """P(Poisson(mu) >= k)."""
    if k <= 0:
        return 1.0
    term = cdf = math.exp(-mu)
    for i in range(1, k):
        term *= mu / i
        cdf += term
    return max(0.0, 1.0 - cdf)


def bounce_scores(snapshots, as_of, lookback=DEFAULT_LOOKBACK,
                  window_min=DEFAULT_WINDOW_MIN,
                  alpha_hours=DEFAULT_ALPHA_HOURS):
    """Each station's bounce-backs over the look-back, against coincidence.

    Uses intervals ending in (as_of - lookback, as_of]. For each station and
    bike type the return rate is shrunk toward the network's (Gamma-Poisson,
    `alpha_hours` of prior exposure), each rental is worth
    1 - exp(-rate * window_min) chance bounces, and the sum is scaled so the
    network's expected total equals its observed total. The raw null ignores
    the "nothing in between" rule and over-predicts; scaling means a station
    stands out only against other stations. Sorted by p_value, then excess
    descending, then station_id.
    """
    empty = pd.DataFrame(columns=list(SCORE_COLUMNS),
                         index=pd.Index([], name="station_id"))
    if snapshots.empty:
        return empty
    as_of = pd.Timestamp(as_of)
    seen = snapshots[(snapshots["ts"] <= as_of)
                     & (snapshots["ts"] > as_of - lookback - pd.Timedelta(
                         minutes=config.MAX_POLL_MINUTES))]
    events = typed_events(seen)
    events = events[(events["t_end"] > as_of - lookback)
                    & (events["t_end"] <= as_of)]
    if events.empty:
        return empty

    stations = sorted(events["station_id"].unique())
    usable = events[events["event"] != OTHER]
    hours = ((usable["t_end"] - usable["t_start"]).dt.total_seconds() / 3600.0
             ).groupby(usable["station_id"]).sum().reindex(stations, fill_value=0.0)
    counts = (events.groupby(["station_id", "event"]).size()
              .unstack(fill_value=0).reindex(index=stations, fill_value=0))
    for column in (RENT_MECH, RENT_EBIKE, RETURN_MECH, RETURN_EBIKE):
        if column not in counts:
            counts[column] = 0

    total_hours = float(hours.sum())
    raw = pd.Series(0.0, index=stations)
    for rent, ret in _RETURN_OF.items():
        network = counts[ret].sum() / total_hours if total_hours > 0 else 0.0
        per_hour = (counts[ret] + alpha_hours * network) / (hours + alpha_hours)
        chance = 1.0 - (-(per_hour / 60.0) * window_min).map(math.exp)
        raw += counts[rent] * chance

    pairs = bounce_pairs(events, window_min)
    bounces = (pairs.groupby("station_id").size()
               .reindex(stations, fill_value=0).astype(int))
    scale = bounces.sum() / raw.sum() if raw.sum() > 0 else 1.0
    expected = raw * scale

    out = pd.DataFrame({
        "rentals": (counts[RENT_MECH] + counts[RENT_EBIKE]).astype(int),
        "bounces": bounces,
        "expected": expected.astype(float),
    }, index=pd.Index(stations, name="station_id"))
    out["excess"] = out["bounces"] - out["expected"]
    out["p_value"] = [_poisson_sf(int(b), float(e))
                      for b, e in zip(out["bounces"], out["expected"])]
    out = (out.reset_index()
           .sort_values("station_id", kind="stable")
           .sort_values("excess", ascending=False, kind="stable")
           .sort_values("p_value", kind="stable")
           .set_index("station_id"))
    return out[list(SCORE_COLUMNS)]
