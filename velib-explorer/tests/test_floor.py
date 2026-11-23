import math
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from velib import feeds, floor, rentals

T0 = datetime(2026, 10, 2, 8, 0, tzinfo=timezone.utc)


def series(station, counts, capacity=20):
    """One poll a minute; each count is the mechanical bikes docked."""
    rows = []
    for i, mech in enumerate(counts):
        ts = pd.Timestamp(T0 + timedelta(minutes=i))
        rows.append({
            "ts": ts, "city": "lyon", "station_id": station, "station_name": station,
            "lat": 45.76, "lon": 4.83, "capacity": capacity, "mechanical": mech,
            "ebike": 0, "bikes": mech, "docks_free": capacity - mech,
            "disabled_bikes": 0, "disabled_docks": 0, "is_installed": True,
            "is_renting": True, "is_returning": True, "last_reported": ts,
        })
    return rows


def frame(rows):
    return pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))


TWICE = [4, 3] + [2] * 90 + [3] + [2] * 90 + [4]
ONCE = [4, 3] + [2] * 180 + [4]


def rates(station_rate):
    lookup = {(s, h): r for s, r in station_rate.items() for h in range(24)}
    return {"mechanical": lookup, "ebike": {}}


def scores(rows, lookup, as_of=None):
    snaps = frame(rows)
    events = rentals.infer_events(snaps)
    return floor.floor_scores(events, as_of or snaps["ts"].max(), lookup)


def test_bikes_left_behind_while_renters_come_are_probably_unusable():
    out = scores(series("X", TWICE) + series("Y", TWICE), rates({"X": 6.0, "Y": 0.1}))
    assert out.loc["X", "floor_mechanical"] == 2
    assert out.loc["X", "floor_minutes_mechanical"] == pytest.approx(180.0)
    assert out.loc["X", "p_unusable_mechanical"] > 0.99
    assert out.loc["X", "expected_unusable"] == pytest.approx(2.0, abs=0.02)
    # Nobody comes to Y, so its two bikes say little: close to the prior.
    assert out.loc["Y", "p_unusable_mechanical"] == pytest.approx(
        0.01 / (0.01 + 0.99 * math.exp(-0.3)), rel=0.01)
    assert list(out.index[:2]) == ["X", "Y"]


def test_a_minimum_reached_only_once_is_not_a_floor():
    out = scores(series("X", ONCE), rates({"X": 6.0}))
    assert out.loc["X", "floor_mechanical"] == 0
    assert out.loc["X", "expected_unusable"] == 0.0


def test_a_station_that_empties_has_no_floor():
    out = scores(series("X", TWICE[:-1] + [1, 0, 0, 1, 0]), rates({"X": 6.0}))
    assert out.loc["X", "floor_mechanical"] == 0


def test_nothing_after_as_of_is_used():
    rows = series("X", TWICE + [1] * 30 + [2] + [1] * 30)
    cutoff = pd.Timestamp(T0 + timedelta(minutes=len(TWICE) - 1))
    out = scores(rows, rates({"X": 6.0}), as_of=cutoff)
    assert out.loc["X", "floor_mechanical"] == 2


def test_floor_is_label_blind():
    snaps = frame(series("X", TWICE))
    blinded = snaps.copy()
    blinded["disabled_bikes"] = pd.NA
    blinded["disabled_docks"] = pd.NA
    as_of = snaps["ts"].max()
    pd.testing.assert_frame_equal(
        floor.floor_scores(rentals.infer_events(snaps), as_of, rates({"X": 6.0})),
        floor.floor_scores(rentals.infer_events(blinded), as_of, rates({"X": 6.0})))
