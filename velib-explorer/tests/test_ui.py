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


from datetime import date, datetime, timedelta, timezone

NOW = datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc)


def _status(running, age_seconds=None, polls=90):
    last = None if age_seconds is None else NOW - timedelta(seconds=age_seconds)
    return {"running": running, "pid": 1 if running else None, "last_poll": last,
            "since": date(2026, 10, 1) if last else None,
            "latest_day": date(2026, 10, 1) if last else None,
            "polls_latest_day": polls if last else 0}


def test_a_running_collector_reports_how_fresh_the_last_poll_is():
    state, headline, detail = ui.describe_collection(_status(True, 40), NOW)
    assert state == "on"
    assert "40 s ago" in headline
    assert "90 polls" in detail


def test_a_running_collector_that_stopped_writing_is_flagged_as_stalled():
    """Alive but silent (the feed is down, the disk is full): say so rather
    than show a reassuring 'collecting'."""
    state, headline, _ = ui.describe_collection(_status(True, 12 * 60), NOW)
    assert state == "stalled"
    assert "12 min" in headline


def test_a_stopped_collector_says_when_it_last_polled():
    state, headline, _ = ui.describe_collection(_status(False, 3 * 3600), NOW)
    assert state == "off"
    assert "3 h ago" in headline


def test_a_stopped_collector_with_no_data_says_so():
    state, headline, detail = ui.describe_collection(_status(False), NOW)
    assert state == "off"
    assert "nothing collected" in headline.lower()
    assert detail == ""


def test_a_just_started_collector_is_waiting_for_its_first_poll():
    state, headline, _ = ui.describe_collection(_status(True), NOW)
    assert state == "on"
    assert "first poll" in headline


def test_heat_ramp_runs_mint_to_amber_to_red():
    colours = ui.heat_columns(pd.Series([0.0, 0.5, 1.0]))
    assert colours.loc[0].tolist() == [43, 158, 115]     # MINT_DIM
    assert colours.loc[1].tolist() == [231, 181, 63]     # AMBER
    assert colours.loc[2].tolist() == [242, 97, 79]      # RED


def test_heat_ramp_clamps_and_draws_a_missing_score_as_healthy():
    """A NaN share used to crash the map layer's int cast."""
    colours = ui.heat_columns(
        pd.Series([-1.0, 2.0, float("nan")], index=["low", "high", "none"]))
    assert colours.loc["low"].tolist() == [43, 158, 115]
    assert colours.loc["high"].tolist() == [242, 97, 79]
    assert colours.loc["none"].tolist() == [43, 158, 115]


def test_heat_columns_assign_straight_onto_a_frame():
    frame = pd.DataFrame({"share": [0.0, 1.0]}, index=[7, 9])
    frame[["r", "g", "b"]] = ui.heat_columns(frame["share"])
    assert frame.loc[9, ["r", "g", "b"]].tolist() == [242, 97, 79]


def test_charts_and_legend_use_the_same_ramp_as_the_maps():
    assert [colour for _, colour in ui.HEAT_SCALE] == list(ui.HEAT_STOPS)
    html = ui.heat_legend_html("0%", "17.5% or worse", "empty rate")
    for stop in ui.HEAT_STOPS:
        assert stop in html
    for label in ("0%", "17.5% or worse", "empty rate"):
        assert label in html


def test_every_dataset_has_a_colour_keyed_by_its_chart_label():
    assert set(ui.source_color_map()) == set(ui.SOURCE_LABELS.values())


def test_rate_columns_share_one_scale_and_follow_the_chart_colours():
    frame = pd.DataFrame({"Empty %": [2.0, 6.0], "Full %": [8.5, 1.0]})
    columns = ui.rate_columns(frame)
    assert columns["Empty %"]["type_config"]["max_value"] == 8.5
    assert columns["Full %"]["type_config"]["max_value"] == 8.5
    assert columns["Empty %"]["type_config"]["color"] == ui.AMBER
    assert columns["Full %"]["type_config"]["color"] == ui.SKY


def test_bar_column_keeps_a_usable_scale_for_an_empty_or_all_zero_column():
    assert ui.bar_column("Score", float("nan"))["type_config"]["max_value"] == 1.0
    assert ui.bar_column("Score", 0)["type_config"]["max_value"] == 1.0
