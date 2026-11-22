"""
The detector: two signals, blended into one ranking.

Signal A, the dock gap, is capacity minus bikes minus free docks — docks holding
something unrentable, or broken themselves. Measured on Lyon it over-counts real
disabled equipment by about 2x, because it cannot tell a broken bike from a
broken dock.

Signal B, Kaspi staleness, is the probability that at least one would-be renter
arrived during a no-rental spell: 1 - exp(-mu * t). It cannot tell a broken bike
from a station nobody visits, which is why it is multiplied by demand rather than
used alone.

NOTHING IN THIS MODULE MAY READ disabled_bikes OR disabled_docks. Those are the
test set. test_ranking_never_reads_the_disabled_labels enforces it.
"""

import math

import pandas as pd

from velib import config

RANKING_COLUMNS = (
    "station_id", "city", "station_name", "lat", "lon", "bikes", "capacity",
    "gap", "idle_minutes", "staleness", "rate_per_hour", "expected_rentals",
    "gap_score", "score", "suspect_bikes", "flags",
)
CERTAINTY_COLUMNS = RANKING_COLUMNS + (
    "likelihood", "broken_estimate", "persistence", "held_since",
)

DEFAULT_WEIGHT_GAP = 0.5
DEFAULT_MIN_BIKES = 1
DEFAULT_MIN_DOCKS = 5
DEFAULT_MIN_PERSIST = 3
FLAG_TOLERANCE = 1e-9
# Beyond this the gap score saturates: 6 dead docks is not twice as urgent as 3.
GAP_SATURATION = 6.0
# A station whose last_reported heartbeat is more than this far behind the poll
# time is flagged as a stale feed reading, not treated as a mechanical fault.
STALE_FEED_MINUTES = 60


def meets(value: float, line: float) -> bool:
    """Whether `value` reaches `line`, absorbing IEEE-754 rounding noise.
    Works on scalars and pandas Series alike."""
    return value >= line - FLAG_TOLERANCE


class RateTable:
    """
    Wraps a {(station_id, hour): rate} table with a fallback chain, so that
    "we have no demand data for this station-hour" (unknown) is never confused
    with "this station has zero demand" (known, and genuinely unsuspicious):

      1. the exact (station_id, hour) rate, if we have observed it — even if
         that rate is exactly 0.0, which is trusted and never overridden;
      2. otherwise that station's own mean rate across whatever hours it HAS
         been observed in;
      3. otherwise the network-wide mean rate across the whole table;
      4. otherwise 0.0, only when the table holds nothing at all.

    Missing data must never silently read as "not suspicious" — a rate that
    was never measured tells us nothing about demand, unlike a measured rate
    of zero, which does.
    """

    def __init__(self, rates):
        self._rates = dict(rates)
        by_station = {}
        for (station_id, _hour), rate in self._rates.items():
            by_station.setdefault(station_id, []).append(rate)
        self._station_mean = {
            station_id: sum(values) / len(values)
            for station_id, values in by_station.items()
        }
        self._global_mean = (
            sum(self._rates.values()) / len(self._rates) if self._rates else 0.0)

    def resolve(self, station_id, hour):
        key = (station_id, int(hour))
        if key in self._rates:
            return self._rates[key]
        if station_id in self._station_mean:
            return self._station_mean[station_id]
        return self._global_mean


def staleness_score(minutes_idle, station_id, hour, rates):
    """
    P(at least one renter arrived during the spell) = 1 - exp(-mu * t).

    Uses the rate for the hour the spell STARTED in, not the hour it happens to
    be observed in: exposure accrues from when the spell began, and keying on
    the poll's hour would silently zero out the signal whenever a spell
    straddles an hour boundary between polls (routine at 2-minute cadence) —
    the rates table simply has no entry for the other hour. A spell crossing
    several hours is still approximated by that single starting rate; with
    spells usually under a couple of hours the error is small next to the
    noise in mu itself.

    `rates` may be a plain {(station_id, hour): rate} dict — used as-is, with a
    fallback chain applied inline (see RateTable) — or a pre-built RateTable,
    which callers making many lookups against the same table (rank_stations)
    should pass to avoid rebuilding the fallback structure on every call.
    """
    table = rates if isinstance(rates, RateTable) else RateTable(rates)
    rate = table.resolve(station_id, hour)
    if rate <= 0 or minutes_idle <= 0:
        return 0.0
    return 1.0 - math.exp(-rate * (minutes_idle / 60.0))


def dock_gap(snapshots):
    """capacity - bikes - docks_free. Negative values are preserved for flagging."""
    if snapshots.empty:
        return pd.Series(dtype="Int32")
    return (snapshots["capacity"].astype("Int32")
            - snapshots["bikes"].astype("Int32")
            - snapshots["docks_free"].astype("Int32"))


def gap_runs(snapshots, min_gap=1):
    """For each station, the trailing run of consecutive polls with a dock gap
    of at least `min_gap` (capacity - bikes - free docks >= min_gap).

    A run ends at a poll with gap < min_gap, or where the time to the next poll
    is more than `config.MAX_POLL_MINUTES` (a collection break restarts the
    run rather than bridging it).

    Single-city by contract: station_id is unique only within a city. Returns a
    DataFrame indexed by `station_id` with columns `persistence` (int, length of
    the trailing run) and `held_since` (Timestamp of the first poll of that run,
    or NaT when `persistence == 0`).
    """
    if snapshots.empty:
        return pd.DataFrame(
            {"persistence": pd.Series(dtype="int64"),
             "held_since": pd.Series(dtype="datetime64[ns, UTC]")},
            index=pd.Index([], name="station_id"),
        )
    if "city" in snapshots.columns:
        cities = set(snapshots["city"].dropna().unique())
        if len(cities) > 1:
            raise ValueError(
                f"gap_runs needs one city at a time, got {sorted(cities)}; "
                "station ids are not unique across cities")

    rows = {}
    for station_id, group in snapshots.sort_values("ts").groupby("station_id", sort=True):
        gaps = (group["capacity"].astype("Float64")
                - group["bikes"].astype("Float64")
                - group["docks_free"].astype("Float64")).fillna(0).tolist()
        times = group["ts"].tolist()
        run = 0
        held_since = pd.NaT
        for i in range(len(gaps) - 1, -1, -1):
            if run > 0:
                gap_minutes = (times[i + 1] - times[i]).total_seconds() / 60.0
                if gap_minutes > config.MAX_POLL_MINUTES:
                    break
            if gaps[i] >= min_gap:
                run += 1
                held_since = times[i]
            else:
                break
        rows[station_id] = (run, held_since)
    out = pd.DataFrame.from_dict(
        rows, orient="index", columns=["persistence", "held_since"])
    out.index.name = "station_id"
    out["persistence"] = out["persistence"].astype("int64")
    return out


def gap_persistence(snapshots, min_gap=1):
    """For each station, how many of the most-recent *consecutive* polls carried
    a dock gap of at least `min_gap` (capacity - bikes - free docks >= min_gap),
    stopping at any collection break longer than `config.MAX_POLL_MINUTES`.

    This is the debounce that separates a standing fault from noise: a rebalancing
    van or a one-poll mis-report scores 1, a bike that has been stuck unrentable
    for ten polls scores 10, and a station whose latest poll is clean scores 0.
    Returns a Series indexed by station_id named `persistence`.
    """
    return gap_runs(snapshots, min_gap=min_gap)["persistence"]


def spells(events):
    """Minutes since each station's last observed rental, as of its last snapshot."""
    columns = ["station_id", "city", "t_end", "idle_minutes", "bikes_start"]
    if events.empty:
        return pd.DataFrame(columns=columns)

    rows = []
    for (_, station_id), group in events.sort_values("t_end").groupby(
            ["city", "station_id"]):
        latest = group.iloc[-1]
        rented = group[group["rentals"].fillna(0) > 0]
        if rented.empty:
            # never seen renting in the window: idle for the whole observed span
            idle = (latest["t_end"] - group.iloc[0]["t_start"]).total_seconds() / 60.0
        else:
            idle = (latest["t_end"] - rented.iloc[-1]["t_end"]).total_seconds() / 60.0
        rows.append({
            "station_id": station_id, "city": latest["city"],
            "t_end": latest["t_end"], "idle_minutes": float(max(idle, 0.0)),
            "bikes_start": latest["bikes_start"],
        })
    return pd.DataFrame(rows, columns=columns)


def rank_stations(snapshots, events, rates, weight_gap=DEFAULT_WEIGHT_GAP,
                  min_bikes=DEFAULT_MIN_BIKES, gap_saturation=GAP_SATURATION):
    """
    One row per station, worst first: renting stations by score, then the
    stations that are not renting (flagged `not_renting`), also by score. Ties
    are broken stably by ascending `station_id` rather than input row order.

    score = weight_gap * max(gap, 0) + (1 - weight_gap) * staleness * suspect_bikes

    Both terms count suspect units: the docks unaccounted for, and the bikes at
    a station that has gone suspiciously quiet. At weight_gap = 1 the round is
    ordered by the absolute dock gap. The old score, gap_score * suspect_bikes,
    let a full station with a 4-dock gap outrank a drained one with 23; on the
    Lyon backtest (choosing on 1-2 Oct, confirming on 3-4 Oct) the absolute gap
    put more disabled bikes on the round. Out-of-service stations go last: a
    mechanic's round is for stations people can rent from, and on Lyon they
    rarely hold a disabled bike. Stations reporting `bikes == 0`,
    `docks_free == 0`, and `capacity > 0` are marked `dark` in `flags`.
    """
    if snapshots.empty:
        return pd.DataFrame(columns=list(RANKING_COLUMNS))

    # drop_duplicates, not groupby().last(): GroupBy.last() takes the last
    # non-null value per column independently, so it can assemble a row from
    # several timestamps. This takes the whole latest row.
    latest = (snapshots.sort_values("ts")
              .drop_duplicates(subset=["city", "station_id"], keep="last")
              .reset_index(drop=True))

    # Single-city by contract, same reason as demand.rate_lookup: station_id is
    # unique only within a city (225 ids are shared between Paris and Lyon), so
    # a two-city frame would either raise inside the station_id-keyed idle_minutes
    # map below or silently mix idle spells from two different stations onto one
    # id. Raise here, at the top, rather than let that happen partway through.
    cities = set(latest["city"].unique())
    if len(cities) > 1:
        raise ValueError(
            f"rank_stations needs one city at a time, got {sorted(cities)}; "
            "station ids are not unique across cities")

    latest["gap"] = dock_gap(latest)

    idle = spells(events).set_index("station_id")["idle_minutes"]
    latest["idle_minutes"] = latest["station_id"].map(idle).fillna(0.0)

    # Key the rate lookup on the hour the idle spell *started*, not the hour of
    # the latest poll: a spell that has been running since 8:55 and is observed
    # at 9:02 is exposure accrued mostly in the 8:00 hour, and using the poll's
    # hour would silently zero out the signal whenever a spell straddles the
    # boundary (rates has no entry for the other hour).
    spell_start = latest["ts"] - pd.to_timedelta(latest["idle_minutes"], unit="m")
    hours = spell_start.dt.hour
    # Built once and reused for every station: RateTable's fallback chain
    # would otherwise be recomputed from scratch on every row.
    rate_table = RateTable(rates)
    latest["staleness"] = [
        staleness_score(m, s, h, rate_table)
        for m, s, h in zip(latest["idle_minutes"], latest["station_id"], hours)
    ]

    # Turnover, exposed so the idle spell can be read to scale: rate_per_hour is
    # the demand mu used for staleness, and expected_rentals = mu * idle_hours is
    # the staleness exponent (staleness = 1 - exp(-expected_rentals)). A long idle
    # at a low-turnover station means few expected rentals, so it is unremarkable;
    # the same idle where many rentals were expected is the suspicious case.
    latest["rate_per_hour"] = [
        float(rate_table.resolve(s, int(h)))
        for s, h in zip(latest["station_id"], hours)
    ]
    latest["expected_rentals"] = (
        latest["rate_per_hour"] * (latest["idle_minutes"] / 60.0)).astype(float)

    gap_positive = latest["gap"].astype("Float64").fillna(0).clip(lower=0)
    latest["gap_score"] = (gap_positive / gap_saturation).clip(upper=1.0).astype(float)

    # How many bikes could plausibly be the broken ones.
    latest["suspect_bikes"] = (latest["bikes"].astype("Float64").fillna(0)
                               + gap_positive).astype(float)

    latest["score"] = (weight_gap * gap_positive
                       + (1.0 - weight_gap) * latest["staleness"]
                       * latest["suspect_bikes"]).astype(float)

    flags = []
    for row in latest.itertuples():
        marks = []
        if pd.notna(row.gap) and row.gap < 0:
            marks.append("negative_gap")
        if not bool(row.is_renting):
            marks.append("not_renting")
        if (pd.notna(row.bikes) and pd.notna(row.docks_free)
                and pd.notna(row.capacity)
                and row.bikes == 0 and row.docks_free == 0
                and row.capacity > 0):
            marks.append("dark")
        if pd.isna(row.last_reported):
            marks.append("no_last_reported")
        else:
            age = (row.ts - row.last_reported).total_seconds() / 60.0
            if age > STALE_FEED_MINUTES:
                marks.append("stale_feed")
        flags.append(",".join(marks))
    latest["flags"] = flags

    ranked = latest[latest["bikes"].astype("Float64").fillna(0) >= min_bikes]
    ranked = (ranked.assign(_renting=ranked["is_renting"].fillna(False).astype(bool))
              .sort_values("station_id", ascending=True, kind="stable")
              .sort_values(["_renting", "score"], ascending=False, kind="stable"))
    return ranked[list(RANKING_COLUMNS)].reset_index(drop=True)


def _has_flag(frame, mark):
    if frame.empty:
        return pd.Series(False, index=frame.index, dtype=bool)
    return frame["flags"].fillna("").str.contains(
        rf"(?:^|,){mark}(?:,|$)", regex=True).astype(bool)


def is_dark(frame):
    """Rows marked `dark` in `flags` (zero bikes, zero free docks, positive
    capacity)."""
    return _has_flag(frame, "dark")


def is_out_of_service(frame):
    """Rows marked either `not_renting` or `dark` in `flags`."""
    return _has_flag(frame, "not_renting") | is_dark(frame)


def certainty_frame(snapshots, events, rates, weight_gap=DEFAULT_WEIGHT_GAP,
                    as_of=None, persist_gap=1):
    """
    Per-station suspicion for the live map: EVERY station (min_bikes=0), each
    with a [0,1] `likelihood`, an integer `broken_estimate`, `persistence`
    (consecutive trailing polls with `gap >= persist_gap`, broken by collection
    gaps longer than `config.MAX_POLL_MINUTES`), and `held_since` (the Timestamp
    of the first poll of that run, or NaT when `persistence == 0`).

    likelihood = weight_gap * gap_score + (1 - weight_gap) * staleness. This is
    the same blend rank_stations multiplies by suspect_bikes for its urgency
    score, but kept in [0,1] here so it can drive colour intensity directly. It
    is a RELATIVE suspicion index, not a calibrated probability, and — Paris
    publishing no disabled counts — cannot be validated there.

    broken_estimate = max(dock gap, 0): docks that are neither free nor holding a
    rentable bike. It cannot tell a broken bike from a broken dock.

    as_of: if given, only snapshots at or before it (and events ending at or
    before it) are used, so the caller can scrub back through time. `rates` are
    passed through unchanged — estimated once over the whole window — because the
    time-varying signal is the gap and the idle spell, which as_of does move;
    re-estimating the slow, weak demand rate per frame is not worth the cost.

    persist_gap: minimum dock gap required on each poll of the persistence run
    passed to `gap_runs` (default 1, matching analyst mode's >=1-dock debounce).

    Builds only on rank_stations, so it inherits the guarantee that no disabled
    label is ever read.
    """
    if as_of is not None and not snapshots.empty:
        snapshots = snapshots[snapshots["ts"] <= as_of]
        if not events.empty:
            events = events[events["t_end"] <= as_of]
    ranked = rank_stations(snapshots, events, rates,
                           weight_gap=weight_gap, min_bikes=0)
    if ranked.empty:
        return ranked.reindex(columns=list(CERTAINTY_COLUMNS))
    ranked = ranked.copy()
    ranked["likelihood"] = (
        weight_gap * ranked["gap_score"]
        + (1.0 - weight_gap) * ranked["staleness"]
    ).clip(0.0, 1.0).astype(float)
    ranked["broken_estimate"] = (ranked["gap"].astype("Float64").fillna(0)
                                 .clip(lower=0).astype(int))
    # persistence and held_since use the same as_of-filtered snapshots, so
    # scrubbing back in time also rewinds how long each fault had persisted.
    runs = gap_runs(snapshots, min_gap=persist_gap)
    ranked["persistence"] = ranked["station_id"].map(runs["persistence"]).fillna(0).astype(int)
    ranked["held_since"] = ranked["station_id"].map(runs["held_since"])
    return ranked[list(CERTAINTY_COLUMNS)]


def flagged(frame, min_persist, min_docks=None, confidence=None):
    """Which certainty_frame rows the detector flags: renting, not dark, the gap
    held for at least `min_persist` polls, and either at least `min_docks`
    unaccounted docks (the rule the page states in plain words) or, for
    analysts, a suspicion of at least `confidence`."""
    if (min_docks is None) == (confidence is None):
        raise ValueError("give exactly one of min_docks or confidence")
    renting = ~_has_flag(frame, "not_renting")
    dark = is_dark(frame)
    held = frame["persistence"] >= min_persist
    if min_docks is not None:
        enough = frame["broken_estimate"] >= min_docks
    else:
        enough = meets(frame["likelihood"], confidence)
    return renting & ~dark & held & enough


def round_candidates(frame, by_score=False):
    """Rows that are not out of service (`~is_out_of_service`), stably ordered
    from ascending `station_id` by `["broken_estimate", "likelihood"]`
    descending, or by `["likelihood", "broken_estimate"]` when `by_score` is
    set."""
    candidates = frame[~is_out_of_service(frame)]
    order = (["likelihood", "broken_estimate"] if by_score
             else ["broken_estimate", "likelihood"])
    return (candidates.sort_values("station_id", ascending=True, kind="stable")
            .sort_values(order, ascending=False, kind="stable")
            .reset_index(drop=True))


def dispatch_round(frame, min_persist, min_docks=None, confidence=None):
    """The mechanic's round: `round_candidates` restricted to `flagged` rows,
    ordered by suspicion when `confidence` is given and by unaccounted docks
    otherwise."""
    keep = flagged(frame, min_persist, min_docks=min_docks, confidence=confidence)
    return round_candidates(frame[keep], by_score=confidence is not None)
