"""One station's day: where its docks were, and what moved."""

from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from velib import feeds, history, rentals

T0 = datetime(2026, 10, 1, 8, 0, tzinfo=timezone.utc)


def snap(offset_min, mechanical, ebike, docks, station="1", capacity=20,
         renting=True):
    ts = pd.Timestamp(T0 + timedelta(minutes=offset_min))
    return {
        "ts": ts, "city": "paris", "station_id": station, "station_name": "S",
        "lat": 48.86, "lon": 2.34, "capacity": capacity,
        "mechanical": mechanical, "ebike": ebike, "bikes": mechanical + ebike,
        "docks_free": docks, "disabled_bikes": None, "disabled_docks": None,
        "is_installed": True, "is_renting": renting, "is_returning": True,
        "last_reported": ts,
    }


def frame(rows):
    return pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))


def test_every_dock_is_in_exactly_one_state_at_every_poll():
    """20 docks = 9 mechanical + 4 electric + 5 free + 2 the feed does not
    account for. The four states must add up to the capacity."""
    docks = history.dock_history(frame([snap(0, 9, 4, 5), snap(1, 8, 4, 6)]),
                                 "1", T0 + timedelta(minutes=5))
    assert list(docks.columns) == list(history.DOCK_COLUMNS)
    first = docks.iloc[0]
    assert (first["mechanical"], first["ebike"], first["free"],
            first["unaccounted"]) == (9, 4, 5, 2)
    states = docks[["mechanical", "ebike", "free", "unaccounted"]].sum(axis=1)
    assert (states == docks["capacity"]).all()


def test_dock_history_is_one_station_one_paris_day_up_to_the_moment_asked():
    late = 13 * 60 + 59                                           # 23:59 Paris
    snaps = frame([
        snap(0, 9, 4, 5), snap(1, 8, 4, 6), snap(2, 7, 4, 7),
        snap(0, 1, 1, 18, station="2"),
        snap(late, 6, 4, 8), snap(late + 2, 5, 4, 9),             # 00:01 next day
    ])
    docks = history.dock_history(snaps, "1", T0 + timedelta(minutes=1))
    assert docks["ts"].tolist() == [pd.Timestamp(T0),
                                    pd.Timestamp(T0 + timedelta(minutes=1))]
    next_day = history.dock_history(snaps, "1", T0 + timedelta(days=1))
    assert len(next_day) == 1 and next_day.iloc[0]["mechanical"] == 5


def test_dock_history_never_reports_negative_unaccounted_docks():
    """The feed sometimes reports more bikes + free docks than capacity."""
    docks = history.dock_history(frame([snap(0, 12, 4, 6)]), "1", T0)
    assert docks.iloc[0]["unaccounted"] == 0


def test_dock_history_puts_every_bike_somewhere_when_the_split_is_missing():
    row = snap(0, 9, 4, 5)
    row["mechanical"] = row["ebike"] = None
    docks = history.dock_history(frame([row]), "1", T0)
    assert docks.iloc[0]["mechanical"] + docks.iloc[0]["ebike"] == 13


def test_dock_history_of_an_unknown_station_is_empty():
    docks = history.dock_history(frame([snap(0, 9, 4, 5)]), "nope", T0)
    assert docks.empty and list(docks.columns) == list(history.DOCK_COLUMNS)
    assert history.dock_history(frame([]), "1", T0).empty


def test_activity_buckets_the_days_rentals_and_returns():
    events = rentals.infer_events(frame([
        snap(0, 9, 4, 5), snap(1, 8, 4, 6), snap(2, 6, 4, 8),     # 1 + 2 rentals
        snap(12, 7, 4, 7),                                         # 1 return
        snap(13, 7, 3, 8),                                         # 1 rental
        snap(1, 1, 1, 18, station="2"), snap(2, 0, 1, 19, station="2"),
    ]))
    moves = history.activity(events, "1", T0 + timedelta(minutes=30), freq="10min")
    assert list(moves.columns) == list(history.ACTIVITY_COLUMNS)
    assert moves["bucket"].tolist() == [pd.Timestamp(T0),
                                        pd.Timestamp(T0 + timedelta(minutes=10))]
    assert moves["rentals"].tolist() == [3, 1]
    assert moves["returns"].tolist() == [0, 1]
    assert moves["uncounted"].tolist() == [0, 0]


def test_activity_counts_the_intervals_it_could_not_use():
    """A van's interval moves no rentals, but the panel should say that an
    interval was set aside rather than silently show a quiet ten minutes."""
    events = rentals.infer_events(frame([
        snap(0, 12, 0, 8), snap(1, 4, 0, 14),                      # van: 8 bikes, 6 docks
        snap(2, 3, 0, 15)]))
    moves = history.activity(events, "1", T0 + timedelta(minutes=5))
    assert moves["rentals"].tolist() == [1]
    assert moves["uncounted"].tolist() == [1]


def test_activity_stops_at_the_moment_asked_and_starts_at_midnight():
    events = rentals.infer_events(frame([
        snap(0, 9, 4, 5), snap(1, 8, 4, 6), snap(20, 7, 4, 7)]))
    moves = history.activity(events, "1", T0 + timedelta(minutes=5))
    assert moves["rentals"].sum() == 1
    assert history.activity(events, "1", T0 + timedelta(days=1)).empty
    assert history.activity(rentals.infer_events(frame([])), "1", T0).empty


M, E, U, F, N = (history.SLOT_MECHANICAL, history.SLOT_EBIKE,
                 history.SLOT_UNACCOUNTED, history.SLOT_FREE, history.SLOT_NONE)


def slots_of(rows, as_of_min=600, **kwargs):
    docks = history.dock_history(frame(rows), "1", T0 + timedelta(minutes=as_of_min))
    return history.slot_history(docks, **kwargs)


def test_slots_start_filled_from_the_bottom_bikes_first():
    slots = slots_of([snap(0, 2, 1, 2, capacity=6)])       # 2 mech, 1 elec, 1 unacc, 2 free
    assert slots.index.tolist() == [1, 2, 3, 4, 5, 6]
    assert slots.iloc[:, 0].tolist() == [M, M, E, U, F, F]


def test_every_column_holds_exactly_the_counts_the_feed_reported():
    rows = [snap(0, 9, 4, 5), snap(1, 8, 4, 6), snap(2, 8, 5, 5), snap(3, 6, 5, 9),
            snap(4, 7, 3, 8)]
    docks = history.dock_history(frame(rows), "1", T0 + timedelta(minutes=9))
    slots = history.slot_history(docks)
    for column, (_, poll) in zip(slots.columns, docks.iterrows()):
        counts = slots[column].value_counts()
        for state, name in ((M, "mechanical"), (E, "ebike"), (F, "free"),
                            (U, "unaccounted")):
            assert counts.get(state, 0) == poll[name], (column, name)


def test_a_rental_changes_one_slot_and_leaves_the_rest_alone():
    slots = slots_of([snap(0, 3, 2, 1, capacity=6), snap(1, 2, 2, 2, capacity=6)])
    before, after = slots.iloc[:, 0], slots.iloc[:, 1]
    assert (before != after).sum() == 1
    changed = before[before != after].index[0]
    assert (before[changed], after[changed]) == (M, F)


def test_the_most_recent_arrival_is_the_one_that_leaves():
    """Last in, first out. So a row that holds a bike all day is the most that
    could have sat there untouched, never an understatement of the churn."""
    slots = slots_of([
        snap(0, 2, 0, 4, capacity=6),      # 2 bikes
        snap(1, 3, 0, 3, capacity=6),      # one arrives
        snap(2, 2, 0, 4, capacity=6),      # one leaves: the arrival, not an old one
    ])
    assert slots.iloc[:, 0].tolist() == slots.iloc[:, 2].tolist()
    assert history.sat_all_day(slots) == 2


def test_sat_all_day_is_the_fewest_bikes_the_station_ever_held():
    slots = slots_of([snap(0, 5, 3, 12), snap(1, 2, 1, 17), snap(2, 6, 4, 10)])
    assert history.sat_all_day(slots) == 3


def test_a_break_in_collection_is_drawn_blank_not_as_a_quiet_spell():
    slots = slots_of([snap(0, 2, 0, 4, capacity=6), snap(1, 2, 0, 4, capacity=6),
                      snap(90, 1, 0, 5, capacity=6)])
    assert slots.shape[1] == 4                              # 3 polls + 1 blank
    blank = slots.iloc[:, 2]
    assert (blank == N).all()
    assert blank.name == pd.Timestamp(T0 + timedelta(minutes=2))
    assert history.sat_all_day(slots) == 1                  # the blank is not a departure


def test_a_station_that_grows_or_over_reports_gets_enough_rows():
    """Capacity 6 then 8, and one poll claiming 9 bikes and free docks in 8."""
    slots = slots_of([snap(0, 2, 0, 4, capacity=6), snap(1, 2, 0, 6, capacity=8),
                      snap(2, 3, 0, 6, capacity=8)])
    assert len(slots) == 9
    assert (slots.iloc[:, 0] == N).sum() == 3
    assert (slots.iloc[:, 2] == N).sum() == 0


def test_slot_history_of_nothing_is_empty():
    slots = history.slot_history(history.dock_history(frame([]), "1", T0))
    assert slots.empty
    assert history.sat_all_day(slots) == 0


def test_unaccounted_since_names_the_slots_unaccounted_now_and_when_each_began():
    slots = slots_of([
        snap(0, 2, 0, 3, capacity=6),      # 1 unaccounted from the start
        snap(1, 2, 0, 3, capacity=6),
        snap(2, 2, 0, 2, capacity=6),      # a second dock goes unaccounted
        snap(3, 2, 0, 2, capacity=6),
    ])
    since = history.unaccounted_since(slots)
    assert sorted(since.values()) == [pd.Timestamp(T0),
                                      pd.Timestamp(T0 + timedelta(minutes=2))]
    for slot in since:
        assert slots.loc[slot].iloc[-1] == U


def test_unaccounted_since_ignores_a_gap_that_has_closed():
    slots = slots_of([snap(0, 2, 0, 3, capacity=6), snap(1, 2, 0, 4, capacity=6)])
    assert history.unaccounted_since(slots) == {}


def test_unaccounted_since_restarts_when_a_dock_was_accounted_for_in_between():
    slots = slots_of([snap(0, 2, 0, 3, capacity=6), snap(1, 2, 0, 4, capacity=6),
                      snap(2, 2, 0, 3, capacity=6)])
    assert list(history.unaccounted_since(slots).values()) == [
        pd.Timestamp(T0 + timedelta(minutes=2))]


def test_unaccounted_since_runs_through_a_break_in_collection():
    """Nothing was seen during the break, so it neither ends nor starts a run."""
    slots = slots_of([snap(0, 2, 0, 3, capacity=6), snap(1, 2, 0, 3, capacity=6),
                      snap(90, 2, 0, 3, capacity=6)])
    assert list(history.unaccounted_since(slots).values()) == [pd.Timestamp(T0)]
    assert history.unaccounted_since(history.slot_history(
        history.dock_history(frame([]), "1", T0))) == {}


def _silence(rows, as_of_min=600):
    snaps = frame(rows)
    as_of = T0 + timedelta(minutes=as_of_min)
    slots = history.slot_history(history.dock_history(snaps, "1", as_of))
    return history.slot_silence(slots, rentals.infer_events(snaps), "1")


def test_each_docks_silence_is_how_long_it_has_held_what_it_holds():
    """Two bikes from 08:00. A third arrives at 08:10 and is still there at
    08:30: it has been silent 20 minutes, the first two 30."""
    quiet = _silence([snap(0, 2, 0, 4, capacity=6), snap(10, 3, 0, 3, capacity=6),
                      snap(30, 3, 0, 3, capacity=6)])
    assert list(quiet.columns) == list(history.SILENCE_COLUMNS)
    assert quiet.loc[[1, 2, 3], "minutes"].tolist() == [30, 30, 20]
    assert quiet.loc[[1, 2, 3], "state"].tolist() == [M, M, M]
    assert quiet.loc[3, "since"] == pd.Timestamp(T0 + timedelta(minutes=10))


def test_a_spell_already_under_way_at_the_first_poll_is_open_ended():
    quiet = _silence([snap(0, 2, 0, 4, capacity=6), snap(10, 3, 0, 3, capacity=6),
                      snap(30, 3, 0, 3, capacity=6)])
    assert quiet.loc[[1, 2, 3], "open_ended"].tolist() == [True, True, False]


def test_a_bike_is_passed_over_by_every_rental_made_while_it_sat():
    """Four bikes; two are rented one after the other and two stay. Each stayer
    was passed over twice. A working bike survives the first pick with 3/4 and
    the second with 2/3, so it would have gone with probability 1 - 1/2."""
    quiet = _silence([snap(0, 4, 0, 2, capacity=6), snap(1, 3, 0, 3, capacity=6),
                      snap(2, 2, 0, 4, capacity=6)])
    stayers = quiet[quiet["state"] == M]
    assert stayers["passed_over"].tolist() == [2, 2]
    assert stayers["p_taken"].tolist() == [pytest.approx(0.5)] * 2


def test_a_bike_nobody_could_have_passed_over_is_not_suspect():
    quiet = _silence([snap(0, 2, 0, 4, capacity=6), snap(30, 2, 0, 4, capacity=6)])
    assert quiet.loc[1, "passed_over"] == 0 and quiet.loc[1, "p_taken"] == 0.0


def test_rentals_before_a_bike_arrived_do_not_count_against_it():
    quiet = _silence([snap(0, 3, 0, 3, capacity=6), snap(1, 2, 0, 4, capacity=6),
                      snap(2, 3, 0, 3, capacity=6), snap(3, 3, 0, 3, capacity=6)])
    assert quiet.loc[3, "passed_over"] == 0          # arrived at 08:02
    assert quiet.loc[1, "passed_over"] == 1


def test_empty_and_unaccounted_docks_have_a_silence_but_no_rental_odds():
    quiet = _silence([snap(0, 2, 0, 3, capacity=6), snap(20, 2, 0, 3, capacity=6)])
    assert quiet.loc[3, "state"] == U and quiet.loc[3, "minutes"] == 20
    assert pd.isna(quiet.loc[3, "p_taken"]) and pd.isna(quiet.loc[6, "p_taken"])


def test_a_break_in_collection_does_not_end_a_docks_silence():
    quiet = _silence([snap(0, 2, 0, 4, capacity=6), snap(1, 2, 0, 4, capacity=6),
                      snap(90, 2, 0, 4, capacity=6)])
    assert quiet.loc[1, "minutes"] == 90


def test_dock_history_can_reach_back_before_today():
    late = 13 * 60 + 58                                           # 23:58 Paris
    snaps = frame([snap(late, 2, 0, 4, capacity=6), snap(late + 4, 2, 0, 4, capacity=6)])
    as_of = T0 + timedelta(minutes=late + 10)
    assert len(history.dock_history(snaps, "1", as_of)) == 1      # today only
    both = history.dock_history(snaps, "1", as_of, start=pd.Timestamp(T0))
    assert len(both) == 2
    assert history.slot_silence(history.slot_history(both),
                                rentals.infer_events(snaps), "1").loc[1, "minutes"] == 4


def test_silence_of_nothing_is_empty():
    empty = history.slot_history(history.dock_history(frame([]), "1", T0))
    quiet = history.slot_silence(empty, rentals.infer_events(frame([])), "1")
    assert quiet.empty and list(quiet.columns) == list(history.SILENCE_COLUMNS)
