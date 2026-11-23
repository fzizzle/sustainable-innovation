from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from velib import feeds, rentals

T0 = datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc)


def snap(offset_min, bikes, docks, mech=None, ebike=None, reported=None,
         station="1", capacity=20, renting=True):
    ts = T0 + timedelta(minutes=offset_min)
    return {
        "ts": pd.Timestamp(ts), "city": "lyon", "station_id": station,
        "station_name": "S", "lat": 45.7, "lon": 4.8, "capacity": capacity,
        "mechanical": mech if mech is not None else bikes,
        "ebike": ebike if ebike is not None else 0,
        "bikes": bikes, "docks_free": docks,
        "disabled_bikes": 0, "disabled_docks": 0,
        "is_installed": True, "is_renting": renting, "is_returning": True,
        "last_reported": pd.Timestamp(ts if reported is None
                                      else T0 + timedelta(minutes=reported)),
    }


def frame(rows):
    return pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))


def test_a_departure_is_bikes_down_and_docks_up():
    events = rentals.infer_events(frame([snap(0, 7, 13), snap(2, 6, 14)]))
    assert len(events) == 1
    row = events.iloc[0]
    assert row["rentals"] == 1
    assert row["returns"] == 0
    assert row["kind"] == rentals.KIND_CLEAN
    assert row["minutes"] == pytest.approx(2.0)


def test_a_return_is_bikes_up_and_docks_down():
    events = rentals.infer_events(frame([snap(0, 7, 13), snap(2, 8, 12)]))
    assert events.iloc[0]["returns"] == 1
    assert events.iloc[0]["rentals"] == 0


def test_no_change_is_a_clean_interval_with_no_rentals():
    """This is the interval that matters: it is the evidence of staleness."""
    events = rentals.infer_events(frame([snap(0, 7, 13), snap(2, 7, 13)]))
    assert events.iloc[0]["kind"] == rentals.KIND_CLEAN
    assert events.iloc[0]["rentals"] == 0
    assert events.iloc[0]["bikes_start"] == 7


def test_a_van_drop_is_ambiguous_not_a_return():
    """Bikes and docks both moving the same way is not a user; exclude it."""
    events = rentals.infer_events(frame([snap(0, 7, 13), snap(2, 12, 13)]))
    assert events.iloc[0]["kind"] == rentals.KIND_AMBIGUOUS


def test_a_capacity_change_is_ambiguous():
    """
    bikes and docks are unchanged (7, 13 -> 7, 13), so the conservation check
    alone would call this clean; only the capacity_changed clause can catch
    it. (A previous version of this fixture also moved docks 13->18, which
    let the conservation check alone mark it ambiguous -- deleting the
    capacity_changed clause from rentals.py broke no test.)
    """
    events = rentals.infer_events(
        frame([snap(0, 7, 13, capacity=20), snap(2, 7, 13, capacity=19)]))
    assert events.iloc[0]["kind"] == rentals.KIND_AMBIGUOUS


def test_unchanged_last_reported_is_still_clean_by_default():
    """
    last_reported is a hardware heartbeat, not a freshness marker. Measured over a
    12-minute probe: it advances for 0-3 stations per minute while bike counts
    change for 165-319. Treating an unmoved stamp as 'no data' would discard
    almost every interval, so the default must NOT gate on it.
    """
    events = rentals.infer_events(
        frame([snap(0, 7, 13, reported=0), snap(2, 7, 13, reported=0)]))
    assert events.iloc[0]["kind"] == rentals.KIND_CLEAN


def test_freshness_gating_is_available_but_opt_in():
    """Kept for a feed that genuinely freezes; never on by default."""
    events = rentals.infer_events(
        frame([snap(0, 7, 13, reported=0), snap(2, 7, 13, reported=0)]),
        require_fresh=True)
    assert events.iloc[0]["kind"] == rentals.KIND_STALE


def test_a_non_renting_station_is_ambiguous():
    events = rentals.infer_events(
        frame([snap(0, 7, 13), snap(2, 7, 13, renting=False)]))
    assert events.iloc[0]["kind"] == rentals.KIND_AMBIGUOUS


def test_multiple_stations_do_not_cross_contaminate():
    events = rentals.infer_events(frame([
        snap(0, 7, 13, station="1"), snap(0, 3, 17, station="2"),
        snap(2, 6, 14, station="1"), snap(2, 3, 17, station="2"),
    ]))
    by_station = events.set_index("station_id")
    assert by_station.loc["1", "rentals"] == 1
    assert by_station.loc["2", "rentals"] == 0


def test_a_shared_station_id_across_cities_does_not_cross_contaminate():
    """
    Station ids are unique only within a city. Paris and Lyon both use small
    integer ids, so the same id can name two unrelated stations. Naive
    differencing across cities can look like a conserved rental by
    coincidence (bikes down at one city's station, docks up at the other's
    unrelated station with the same id) -- grouping must include city.
    """
    rows = [
        {**snap(0, 7, 13, station="1"), "city": "paris"},
        {**snap(0, 3, 17, station="1"), "city": "lyon"},
        {**snap(2, 6, 14, station="1"), "city": "paris"},   # paris: rental
        {**snap(2, 3, 18, station="1"), "city": "lyon"},    # lyon: docks up alone
    ]
    events = rentals.infer_events(frame(rows))
    by_city = events.set_index("city")
    assert len(events) == 2
    assert by_city.loc["paris", "rentals"] == 1
    assert by_city.loc["paris", "returns"] == 0
    assert by_city.loc["paris", "kind"] == rentals.KIND_CLEAN
    assert by_city.loc["lyon", "kind"] == rentals.KIND_AMBIGUOUS
    assert by_city.loc["lyon", "rentals"] == 0
    assert by_city.loc["lyon", "returns"] == 0


def test_a_long_gap_is_still_one_interval_with_its_real_duration():
    """The poller stopped for an hour. The interval is an hour, not two minutes."""
    events = rentals.infer_events(frame([snap(0, 7, 13), snap(60, 6, 14)]))
    assert events.iloc[0]["minutes"] == pytest.approx(60.0)


def test_single_snapshot_yields_no_events():
    assert rentals.infer_events(frame([snap(0, 7, 13)])).empty


def test_empty_input_returns_the_event_schema():
    out = rentals.infer_events(frame([]))
    assert list(out.columns) == list(rentals.EVENT_COLUMNS)


def test_rentals_on_day_totals_each_station_up_to_the_moment_asked():
    events = rentals.infer_events(frame([
        snap(0, 9, 11), snap(1, 8, 12), snap(2, 6, 14),          # 1 + 2 rentals
        snap(3, 7, 13),                                           # a return
        snap(4, 5, 15),                                           # 2 more, after as_of
        snap(0, 4, 16, station="2"), snap(1, 3, 17, station="2"),
    ]))
    day = rentals.rentals_on_day(events, T0 + timedelta(minutes=3))
    assert day.loc["1", "day_rentals"] == 3
    assert day.loc["2", "day_rentals"] == 1
    assert day.loc["1", "day_since"] == pd.Timestamp(T0)


def test_rentals_on_day_starts_again_at_midnight_paris_time():
    """Yesterday's rentals are not today's, and 'since' is never before midnight
    even when the interval that straddles it began the evening before. The day
    is Paris's: in October it starts at 22:00 UTC."""
    late = 13 * 60 + 58                                           # 23:58 Paris
    events = rentals.infer_events(frame([
        snap(late, 9, 11), snap(late + 1, 7, 13),                 # 2, yesterday
        snap(late + 3, 6, 14),                                    # 1, ends 00:01
        snap(late + 5, 5, 15),                                    # 1, today
    ]))
    midnight = (pd.Timestamp(T0).tz_convert("Europe/Paris").normalize()
                + pd.Timedelta(days=1)).tz_convert("UTC")
    day = rentals.rentals_on_day(events, midnight + pd.Timedelta(minutes=10))
    assert day.loc["1", "day_rentals"] == 2
    assert day.loc["1", "day_since"] == midnight


def test_rentals_on_day_does_not_count_what_a_van_took():
    """An ambiguous interval already carries zero rentals; the day total must
    not resurrect it."""
    events = rentals.infer_events(frame([
        snap(0, 12, 8), snap(1, 4, 16, capacity=22), snap(2, 3, 17, capacity=22)]))
    day = rentals.rentals_on_day(events, T0 + timedelta(minutes=5))
    assert day.loc["1", "day_rentals"] == 1


def test_rentals_on_day_is_empty_when_nothing_was_seen_that_day():
    events = rentals.infer_events(frame([snap(0, 9, 11), snap(1, 8, 12)]))
    day = rentals.rentals_on_day(events, T0 + timedelta(days=3))
    assert day.empty and list(day.columns) == ["day_rentals", "day_since"]
    assert rentals.rentals_on_day(rentals.infer_events(frame([])), T0).empty


def test_rentals_are_counted_per_bike_type():
    """K2 keeps mechanical and electric demand apart: a fall in one type's count
    on a clean interval is a rental of that type."""
    events = rentals.infer_events(frame([
        snap(0, 7, 13, mech=4, ebike=3), snap(1, 6, 14, mech=3, ebike=3)]))
    row = events.iloc[0]
    assert row["rentals_mechanical"] == 1
    assert row["rentals_ebike"] == 0


def test_an_ambiguous_interval_has_no_typed_rentals():
    events = rentals.infer_events(frame([
        snap(0, 7, 13, mech=4, ebike=3), snap(1, 5, 13, mech=3, ebike=2)]))
    row = events.iloc[0]
    assert row["kind"] == rentals.KIND_AMBIGUOUS
    assert row["rentals_mechanical"] == 0
    assert row["rentals_ebike"] == 0
