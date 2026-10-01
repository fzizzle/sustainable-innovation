import pytest

from velib.ui import default_min_obs


def test_floor_scales_with_the_length_of_the_dataset():
    assert default_min_obs(4227) == 1056   # Dec 2025: a quarter of 15 days
    assert default_min_obs(7866) == 1966   # 2020-21 archive


def test_short_dataset_keeps_a_usable_floor():
    """
    The live log had 4 snapshots. A fixed floor of 1000 left 0 of 1,440 stations
    visible, making the whole dataset look empty.
    """
    assert default_min_obs(4) == 1
    assert default_min_obs(40) == 10


def test_empty_dataset_does_not_crash():
    assert default_min_obs(0) == 0


def test_coverage_is_a_share_of_the_period():
    from velib.ui import coverage_pct
    assert coverage_pct(4227, 4227) == 100.0
    assert coverage_pct(1056, 4227) == pytest.approx(24.98, abs=0.01)
    assert coverage_pct(3, 4227) == pytest.approx(0.07, abs=0.01)


def test_coverage_handles_an_empty_dataset():
    import math
    from velib.ui import coverage_pct
    assert math.isnan(coverage_pct(0, 0))


import pandas as pd

from velib import feeds, poller, ui


def _snap_row(ts, station_id, lat, lon):
    return {
        "ts": pd.Timestamp(ts), "city": "paris", "station_id": station_id,
        "station_name": f"S{station_id}", "lat": lat, "lon": lon,
        "capacity": 20, "mechanical": 5, "ebike": 0, "bikes": 5, "docks_free": 10,
        "disabled_bikes": None, "disabled_docks": None,
        "is_installed": True, "is_renting": True, "is_returning": True,
        "last_reported": pd.Timestamp(ts),
    }


def test_snapshot_mtime_is_zero_for_a_missing_city(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    assert ui.snapshot_mtime("paris") == 0.0


def test_snapshot_mtime_reflects_written_files(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    frame = pd.DataFrame([_snap_row("2026-10-01T08:00Z", "1", 48.863, 2.343)],
                         columns=list(feeds.SNAPSHOT_COLUMNS))
    poller.append_snapshot(frame)
    assert ui.snapshot_mtime("paris") > 0.0


def test_load_focus_data_clips_to_the_box(tmp_path, monkeypatch):
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path)
    frame = pd.DataFrame([
        _snap_row("2026-10-01T08:00Z", "inside", 48.8636, 2.3426),   # Les Halles
        _snap_row("2026-10-01T08:00Z", "outside", 48.847, 2.33),     # south, out
    ], columns=list(feeds.SNAPSHOT_COLUMNS))
    poller.append_snapshot(frame)
    focus = (48.860, 48.872, 2.338, 2.356)
    snaps, events, rates = ui._load_focus_data("paris", focus)
    assert set(snaps["station_id"]) == {"inside"}
