from datetime import datetime, timedelta, timezone

import pandas as pd

from velib import feeds, rentals, sweep

T0 = datetime(2026, 9, 29, 8, 0, tzinfo=timezone.utc)


def snap(offset_min, station, bikes=7, docks=13, capacity=20, disabled=0):
    ts = T0 + timedelta(minutes=offset_min)
    return {
        "ts": pd.Timestamp(ts), "city": "lyon", "station_id": station,
        "station_name": f"S{station}", "lat": 45.7, "lon": 4.8,
        "capacity": capacity, "mechanical": bikes, "ebike": 0, "bikes": bikes,
        "docks_free": docks, "disabled_bikes": disabled, "disabled_docks": 0,
        "is_installed": True, "is_renting": True, "is_returning": True,
        "last_reported": pd.Timestamp(ts),
    }


def build():
    rows = []
    for m in range(0, 61, 10):
        rows.append(snap(m, "hit", bikes=7, docks=10, disabled=3))
        rows.append(snap(m, "miss", bikes=7, docks=13, disabled=0))
    snaps = pd.DataFrame(rows, columns=list(feeds.SNAPSHOT_COLUMNS))
    return snaps, rentals.infer_events(snaps), {("hit", 8): 6.0, ("miss", 8): 6.0}


def test_sweep_covers_every_requested_weight():
    snaps, events, rates = build()
    out = sweep.sweep_weights(snaps, events, rates, weights=[0.0, 0.5, 1.0], k=1)
    assert list(out["weight_gap"]) == [0.0, 0.5, 1.0]
    assert "precision_at_k" in out.columns
    assert "lift_over_random" in out.columns


def test_sweep_has_a_default_grid():
    snaps, events, rates = build()
    out = sweep.sweep_weights(snaps, events, rates, k=1)
    assert len(out) >= 5
    assert out["weight_gap"].min() == 0.0
    assert out["weight_gap"].max() == 1.0


def test_sweep_of_empty_data_returns_the_schema():
    empty = pd.DataFrame(columns=list(feeds.SNAPSHOT_COLUMNS))
    out = sweep.sweep_weights(empty, rentals.infer_events(empty), {})
    assert list(out.columns) == ["weight_gap", "precision_at_k", "lift_over_random"]
