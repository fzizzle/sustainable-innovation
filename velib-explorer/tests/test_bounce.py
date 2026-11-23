from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from velib import bounce, feeds

T0 = datetime(2026, 10, 1, 8, 0, tzinfo=timezone.utc)
CAPACITY = 20


def snap(offset_min, mechanical, ebike=0, station="1", city="lyon",
         disabled=0, capacity=CAPACITY, renting=True):
    ts = pd.Timestamp(T0 + timedelta(minutes=offset_min))
    bikes = None if pd.isna(mechanical) or pd.isna(ebike) else mechanical + ebike
    known = mechanical if pd.isna(ebike) else (ebike if pd.isna(mechanical) else bikes)
    return {
        "ts": ts, "city": city, "station_id": station,
        "station_name": f"S{station}", "lat": 45.7, "lon": 4.8,
        "capacity": capacity, "mechanical": mechanical, "ebike": ebike,
        "bikes": bikes if bikes is not None else known,
        "docks_free": capacity - (bikes if bikes is not None else known),
        "disabled_bikes": disabled, "disabled_docks": 0,
        "is_installed": True, "is_renting": renting, "is_returning": True,
        "last_reported": ts,
    }


def frame(rows):
    return pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))


def series(station, minutes_and_counts):
    """[(minute, mechanical, ebike), ...] for one station."""
    return [snap(m, mech, eb, station=station) for m, mech, eb in minutes_and_counts]


# --- Task 1: typed events and pairs -------------------------------------

def test_a_rent_then_same_type_return_within_the_window_is_a_bounce():
    snaps = frame(series("1", [(0, 5, 0), (1, 4, 0), (2, 5, 0)]))
    pairs = bounce.bounce_pairs(bounce.typed_events(snaps), window_min=2)
    assert len(pairs) == 1
    assert pairs.iloc[0]["minutes"] == 1.0
    assert pairs.iloc[0]["bike_type"] == "mechanical"


def test_a_return_beyond_the_window_is_not_a_bounce():
    snaps = frame(series("1", [(0, 5, 0), (1, 4, 0), (2, 4, 0), (3, 4, 0),
                               (4, 5, 0)]))
    pairs = bounce.bounce_pairs(bounce.typed_events(snaps), window_min=2)
    assert len(pairs) == 0


def test_any_other_change_in_between_breaks_the_pair():
    snaps = frame(series("1", [(0, 5, 0), (1, 4, 0), (2, 4, 1), (3, 5, 1)]))
    pairs = bounce.bounce_pairs(bounce.typed_events(snaps), window_min=5)
    assert len(pairs) == 0


def test_a_different_type_return_is_not_a_bounce():
    snaps = frame(series("1", [(0, 5, 0), (1, 4, 0), (2, 4, 1)]))
    pairs = bounce.bounce_pairs(bounce.typed_events(snaps), window_min=5)
    assert len(pairs) == 0


def test_a_collection_break_is_never_bridged():
    snaps = frame(series("1", [(0, 5, 0), (1, 4, 0), (9, 5, 0)]))
    events = bounce.typed_events(snaps)
    assert events["event"].tolist() == [bounce.RENT_MECH, bounce.OTHER]
    assert len(bounce.bounce_pairs(events, window_min=10)) == 0


def test_missing_type_split_is_other():
    snaps = frame(series("1", [(0, 5, 0), (1, 4, pd.NA)]))
    events = bounce.typed_events(snaps)
    assert events["event"].tolist() == [bounce.OTHER]


def test_a_van_move_is_other():
    snaps = frame(series("1", [(0, 9, 0), (1, 5, 0)]))
    assert bounce.typed_events(snaps)["event"].tolist() == [bounce.OTHER]


def test_each_event_kind_is_typed():
    snaps = frame(series("1", [(0, 5, 2), (1, 4, 2), (2, 4, 1), (3, 5, 1),
                               (4, 5, 2), (5, 5, 2)]))
    assert bounce.typed_events(snaps)["event"].tolist() == [
        bounce.RENT_MECH, bounce.RENT_EBIKE, bounce.RETURN_MECH,
        bounce.RETURN_EBIKE, bounce.QUIET]


def test_bounce_is_label_blind():
    rows = series("1", [(0, 5, 0), (1, 4, 0), (2, 5, 0)])
    snaps = frame(rows)
    blinded = snaps.copy()
    blinded["disabled_bikes"] = pd.NA
    blinded["disabled_docks"] = pd.NA
    pd.testing.assert_frame_equal(bounce.typed_events(snaps),
                                  bounce.typed_events(blinded))
    pd.testing.assert_frame_equal(
        bounce.bounce_pairs(bounce.typed_events(snaps), window_min=2),
        bounce.bounce_pairs(bounce.typed_events(blinded), window_min=2))


def test_typed_events_refuses_two_cities():
    rows = [snap(0, 5, city="lyon"), snap(0, 5, city="paris")]
    with pytest.raises(ValueError):
        bounce.typed_events(frame(rows))


# --- Task 2: station scores ---------------------------------------------

def walk(station, steps, start=10, t0=0):
    """Polls one minute apart; each step changes the mechanical count."""
    rows, mech = [snap(t0, start, station=station)], start
    for i, step in enumerate(steps, start=1):
        mech += step
        rows.append(snap(t0 + i, mech, station=station))
    return rows


BOUNCE = [-1, +1]
SLOW = [-1, 0, 0, 0, +1]


def mixed():
    bad = walk("bad", BOUNCE * 4 + SLOW * 2)
    busy = walk("busy", SLOW * 29 + BOUNCE)
    return frame(bad + busy)


def as_of(snaps):
    return snaps["ts"].max()


def test_a_station_with_repeated_bounces_outranks_a_busy_clean_one():
    snaps = mixed()
    scores = bounce.bounce_scores(snaps, as_of(snaps))
    assert scores.index[0] == "bad"
    assert scores.loc["bad", "bounces"] == 4
    assert scores.loc["bad", "rentals"] == 6
    assert scores.loc["busy", "bounces"] == 1


def test_no_returns_in_the_lookback_uses_the_prior_not_zero():
    snaps = frame(walk("lonely", BOUNCE) + walk("other", SLOW * 5))
    scores = bounce.bounce_scores(snaps, as_of(snaps))
    row = scores.loc["lonely"]
    assert row["expected"] > 0
    assert 0.01 < row["p_value"] < 1


def test_network_excess_is_zero_after_calibration():
    snaps = mixed()
    scores = bounce.bounce_scores(snaps, as_of(snaps))
    assert abs(scores["excess"].sum()) < 1e-9


def test_events_outside_the_lookback_are_ignored():
    late = 25 * 60
    rows = walk("old", BOUNCE) + [snap(late, 10, station="old")]
    rows += walk("now", SLOW, t0=late - 5)
    snaps = frame(rows)
    scores = bounce.bounce_scores(snaps, as_of(snaps))
    # A station with no interval in the look-back is absent: nothing seen.
    assert scores["bounces"].get("old", 0) == 0
    assert "now" in scores.index


def test_a_station_with_no_bounces_has_p_value_one():
    snaps = mixed()
    snaps = frame(walk("calm", SLOW * 3) + snaps.to_dict("records"))
    scores = bounce.bounce_scores(snaps, as_of(snaps))
    assert scores.loc["calm", "p_value"] == 1.0
    assert scores.loc["calm", "excess"] < 0


def test_scores_are_label_blind():
    snaps = mixed()
    blinded = snaps.copy()
    blinded["disabled_bikes"] = pd.NA
    blinded["disabled_docks"] = pd.NA
    pd.testing.assert_frame_equal(bounce.bounce_scores(snaps, as_of(snaps)),
                                  bounce.bounce_scores(blinded, as_of(snaps)))


def test_poll_jitter_does_not_shrink_the_window():
    """Real polls land a few microseconds over a minute apart; a return two
    polls after the rental is still inside a 2-minute window."""
    step = timedelta(seconds=60.0001)
    rows = [snap(0, 5), snap(0, 4), snap(0, 4), snap(0, 5)]
    for i, row in enumerate(rows):
        row["ts"] = row["last_reported"] = pd.Timestamp(T0 + i * step)
    pairs = bounce.bounce_pairs(bounce.typed_events(frame(rows)), window_min=2)
    assert len(pairs) == 1
