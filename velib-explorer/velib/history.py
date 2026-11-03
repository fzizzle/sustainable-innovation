"""
One station's day, from the minute-by-minute snapshots: where its docks were,
and what moved.

The feed publishes counts per station, never per dock — how many docks hold a
rentable bike (mechanical or electric), how many are free, and the station's
capacity. So a dock's history here is the history of the station's docks as a
whole: at every poll each dock is in exactly one of four states, and the fourth,
"unaccounted", is whatever the other three leave over. Which dock held which
bike is not something the feed can tell anyone.
"""

import pandas as pd

from velib import config, rentals

DOCK_COLUMNS = ("ts", "mechanical", "ebike", "free", "unaccounted", "capacity",
                "is_renting")
ACTIVITY_COLUMNS = ("bucket", "rentals", "returns", "uncounted")


def _day_start(as_of):
    return config.day_start(as_of)


def dock_history(snapshots, station_id, as_of, start=None):
    """
    The state of one station's docks at every poll from `start` (by default the
    beginning of as_of's day in Paris) up to as_of. mechanical + ebike + free +
    unaccounted is the capacity, except where the feed reports more bikes and
    free docks than it has docks; there unaccounted is 0 rather than negative.
    """
    if snapshots.empty:
        return pd.DataFrame(columns=list(DOCK_COLUMNS))
    as_of = pd.Timestamp(as_of)
    start = _day_start(as_of) if start is None else pd.Timestamp(start)
    day = snapshots[(snapshots["station_id"] == station_id)
                    & (snapshots["ts"] >= start)
                    & (snapshots["ts"] <= as_of)].sort_values("ts")
    bikes = day["bikes"].astype("Float64").fillna(0)
    # The split is occasionally missing; the total is not. Whatever is not known
    # to be electric is drawn as mechanical, so every bike is still on the chart.
    ebike = day["ebike"].astype("Float64").fillna(0).clip(upper=bikes)
    free = day["docks_free"].astype("Float64").fillna(0)
    capacity = day["capacity"].astype("Float64")
    out = pd.DataFrame({
        "ts": day["ts"],
        "mechanical": bikes - ebike,
        "ebike": ebike,
        "free": free,
        "unaccounted": (capacity - bikes - free).clip(lower=0).fillna(0),
        "capacity": capacity,
        "is_renting": day["is_renting"].astype(bool),
    })
    for column in ("mechanical", "ebike", "free", "unaccounted"):
        out[column] = out[column].astype(int)
    return out[list(DOCK_COLUMNS)].reset_index(drop=True)


def activity(events, station_id, as_of, freq="10min"):
    """
    One station's rentals and returns per time bucket on as_of's Paris day, up to
    as_of, plus how many intervals in the bucket could not be used (a van, a
    capacity change, a station that stopped renting). Buckets with no interval
    at all are absent. Like rentals.rentals_on_day, this is a floor: a rental and
    a return inside one poll interval cancel out.
    """
    if events.empty:
        return pd.DataFrame(columns=list(ACTIVITY_COLUMNS))
    as_of = pd.Timestamp(as_of)
    day = events[(events["station_id"] == station_id)
                 & (events["t_end"] > _day_start(as_of))
                 & (events["t_end"] <= as_of)]
    if day.empty:
        return pd.DataFrame(columns=list(ACTIVITY_COLUMNS))
    grouped = day.assign(
        bucket=day["t_end"].dt.floor(freq),
        uncounted=(day["kind"] != rentals.KIND_CLEAN).astype(int),
    ).groupby("bucket")
    out = grouped[["rentals", "returns", "uncounted"]].sum().astype(int)
    return out.reset_index()[list(ACTIVITY_COLUMNS)]


# --------------------------------------------------------------------------- #
# Dock slots. The same day, drawn one row per dock.
#
# The feed gives counts, so the rows are slots, not the station's numbered
# docks: nothing says which physical dock a bike is in. The counts are laid onto
# the rows so that as little as possible changes from one poll to the next, and
# when a bike has to leave it is the most recent arrival that goes (last in,
# first out). That choice is the conservative one for this tool: a row that
# holds a bike from the first poll to the last is the MOST that could have sat
# there untouched all day. The truth may be fewer; it cannot be more.
# --------------------------------------------------------------------------- #

SLOT_NONE, SLOT_MECHANICAL, SLOT_EBIKE, SLOT_UNACCOUNTED, SLOT_FREE = range(5)

# Bottom-up fill order, with the dock_history column each state is counted in.
SLOT_STATES = ((SLOT_MECHANICAL, "mechanical"), (SLOT_EBIKE, "ebike"),
               (SLOT_UNACCOUNTED, "unaccounted"), (SLOT_FREE, "free"))
_OCCUPIED = (SLOT_MECHANICAL, SLOT_EBIKE, SLOT_UNACCOUNTED)


def slot_history(docks, gap_minutes=5):
    """
    dock_history as a grid: one row per dock slot (1 at the bottom), one column
    per poll, each cell a SLOT_* state. Every column holds exactly the counts
    the feed reported at that poll.

    There are as many rows as the most docks the station ever reported that day
    (its capacity, or more where the feed over-counts); rows it does not have
    at a given poll are SLOT_NONE. A break in collection longer than gap_minutes
    is given a column of SLOT_NONE just after the last poll before it, so the
    chart shows a hole instead of stretching that poll across the break.
    """
    if docks.empty:
        return pd.DataFrame()
    names = [name for _, name in SLOT_STATES]
    counts = docks[names].astype(int)
    rows = int(max(counts.sum(axis=1).max(), docks["capacity"].fillna(0).max()))
    gap = pd.Timedelta(minutes=gap_minutes)

    state = [SLOT_NONE] * rows
    since = [0] * rows                  # the poll at which each slot took its state
    columns, previous = {}, None
    for poll, (ts, row) in enumerate(zip(docks["ts"], counts.itertuples(index=False))):
        if previous is not None and ts - previous > gap:
            columns[previous + pd.Timedelta(minutes=1)] = [SLOT_NONE] * rows
        target = {code: int(getattr(row, name)) for code, name in SLOT_STATES}
        target[SLOT_NONE] = rows - sum(target.values())

        # Release what each state has too many of. An occupied slot gives up its
        # most recent arrival, topmost first; an empty one is refilled where it
        # was most recently emptied, lowest first, so a return goes back into
        # the gap a rental left.
        released = []
        for code in target:
            held = [slot for slot in range(rows) if state[slot] == code]
            surplus = len(held) - target[code]
            if surplus > 0:
                topmost = code in _OCCUPIED
                held.sort(key=lambda slot: (-since[slot], -slot if topmost else slot))
                released += held[:surplus]
        for slot in released:
            state[slot] = None
        released.sort()
        for code in (*[code for code, _ in SLOT_STATES], SLOT_NONE):
            short = target[code] - state.count(code)
            for slot in released[:short]:
                state[slot], since[slot] = code, poll
            released = released[short:]

        columns[ts] = list(state)
        previous = ts
    return pd.DataFrame(columns, index=pd.RangeIndex(1, rows + 1, name="slot"))


def sat_all_day(slots):
    """
    How many slots held the same kind of bike at every poll: the most bikes that
    could have sat at the station untouched all day (see the note above — an
    upper bound, not a count of broken bikes). Breaks in collection are skipped.
    """
    if slots.empty:
        return 0
    polled = slots.loc[:, (slots != SLOT_NONE).any(axis=0)]
    if polled.empty:
        return 0
    first = polled.iloc[:, 0]
    unchanged = polled.eq(first, axis=0).all(axis=1)
    return int((unchanged & first.isin([SLOT_MECHANICAL, SLOT_EBIKE])).sum())


def unaccounted_since(slots):
    """
    The slots that are unaccounted for at the last poll, each with the time its
    current unbroken spell began: {slot: timestamp}. On a flagged station these
    are its flagged docks. A break in collection neither ends a spell nor starts
    one; a dock that was accounted for in between starts again.
    """
    if slots.empty:
        return {}
    polled = slots.loc[:, (slots != SLOT_NONE).any(axis=0)]
    since = {}
    for slot, row in polled.iterrows():
        if row.iloc[-1] != SLOT_UNACCOUNTED:
            continue
        other = row[row != SLOT_UNACCOUNTED]
        spell = row if other.empty else row.loc[row.index > other.index[-1]]
        since[slot] = spell.index[0]
    return since


# --------------------------------------------------------------------------- #
# Silence, dock by dock.
#
# The detector's staleness asks of a whole station: given how often it rents,
# how surprising is it that nothing has been rented for this long? The same
# question can be put to one dock: this bike has sat here since some moment,
# and in that time riders took other bikes from the station. Had it been a
# working bike, any of those riders might have taken it instead.
#
# If a rider picks at random among the b bikes on offer, a given bike is passed
# over with probability (b - 1) / b; across an interval that saw r rentals from
# b bikes, (b - r) / b. Multiplying over every interval since the bike arrived
# gives the chance a working bike would still be sitting there, and one minus
# that is the dock's own staleness: the chance it would have gone by now.
#
# Two honest limits. It leans on the slot model, which keeps the longest-seated
# bikes seated, so both the silence and the odds are the most the counts allow,
# not a measurement of one physical bike. And riders do not pick at random:
# mechanical and electric bikes are pooled here, and a bike nobody wants for a
# visible reason is passed over without being broken in any way the feed sees.
# --------------------------------------------------------------------------- #

SILENCE_COLUMNS = ("state", "since", "minutes", "open_ended", "passed_over",
                   "p_taken")


def slot_silence(slots, events, station_id):
    """
    Per dock slot, as of the last poll in `slots`: what it holds (state), since
    when without a break (since, minutes), whether that spell was already under
    way at the first poll (open_ended, so the true silence is longer), and for a
    slot holding a bike how many rentals passed it over and the chance a working
    bike would have been taken by now (passed_over, p_taken; p_taken is missing
    for a slot that holds no bike). Breaks in collection do not end a spell.
    """
    empty = pd.DataFrame(columns=list(SILENCE_COLUMNS),
                         index=pd.RangeIndex(0, name="slot"))
    if slots.empty:
        return empty
    polled = slots.loc[:, (slots != SLOT_NONE).any(axis=0)]
    if polled.empty:
        return empty
    first, last = polled.columns[0], polled.columns[-1]
    clean = events[(events["station_id"] == station_id)
                   & (events["kind"] == rentals.KIND_CLEAN)
                   & (events["bikes_start"] > 0)]
    rows = {}
    for slot, row in polled.iterrows():
        state = row.iloc[-1]
        if state == SLOT_NONE:
            continue
        changed = row[row != state]
        since = first if changed.empty else row.index[row.index > changed.index[-1]][0]
        passed, taken = 0, float("nan")
        if state in (SLOT_MECHANICAL, SLOT_EBIKE):
            during = clean[(clean["t_start"] >= since) & (clean["t_end"] <= last)]
            on_offer = during["bikes_start"].astype(float)
            rented = during["rentals"].astype(float).clip(upper=on_offer)
            passed = int(rented.sum())
            taken = 1.0 - float(((on_offer - rented) / on_offer).prod())
        rows[slot] = (int(state), since,
                      int(round((last - since).total_seconds() / 60)),
                      bool(since == first), passed, taken)
    out = pd.DataFrame.from_dict(rows, orient="index", columns=list(SILENCE_COLUMNS))
    out.index.name = "slot"
    return out
