import pandas as pd
import pyarrow as pa

from velib import config


def test_paths_point_at_the_real_project_layout():
    assert config.APP_ROOT.name == "velib-explorer"
    assert config.RAW_DIR.name == "velib-data"
    assert config.RAW_DIR.is_dir(), "the collector directory must exist"
    assert config.DATA_DIR == config.APP_ROOT / "data"


def test_sources_are_the_three_agreed_identifiers():
    assert config.SOURCES == ("archive2021", "kaggle2025", "live")


def test_unified_schema_has_the_agreed_columns_and_types():
    schema = config.unified_schema()
    assert schema.names == list(config.UNIFIED_COLUMNS)
    assert schema.field("ts").type == pa.timestamp("us", tz="UTC")
    assert schema.field("station_key").type == pa.string()
    assert schema.field("bikes").type == pa.int32()
    assert schema.field("operative").type == pa.bool_()


def test_generated_paths_are_under_data_dir():
    assert config.source_parquet("live").parent == config.DATA_DIR
    assert config.agg_path("station", "live").parent == config.DATA_DIR
    assert config.agg_path("station", "live").name == "agg_station_live.parquet"


def test_region_contains_is_an_inclusive_box():
    r = config.Region("test", min_lat=48.0, max_lat=49.0, min_lon=2.0, max_lon=3.0)
    assert r.contains(48.5, 2.5) is True or bool(r.contains(48.5, 2.5))
    assert not r.contains(47.9, 2.5)   # south of the box
    assert not r.contains(48.5, 3.1)   # east of the box
    assert bool(r.contains(48.0, 2.0)) and bool(r.contains(49.0, 3.0))  # edges included


def test_region_clip_drops_rows_outside_and_nan_coords():
    r = config.Region("test", min_lat=48.0, max_lat=49.0, min_lon=2.0, max_lon=3.0)
    frame = pd.DataFrame({
        "lat": [48.5, 47.0, 48.5, float("nan")],
        "lon": [2.5, 2.5, 3.5, 2.5],
        "tag": ["in", "south", "east", "nan"],
    })
    kept = r.clip(frame)
    assert kept["tag"].tolist() == ["in"]


def test_default_region_is_the_central_paris_core():
    r = config.REGION
    assert r is not None
    # Saint-Sulpice is inside; Benjamin Godard (west) and Hopital Mondor (south) are not.
    assert bool(r.contains(48.85165, 2.33081))
    assert not r.contains(48.86598, 2.27572)
    assert not r.contains(48.79892, 2.45375)


def test_live_focus_is_a_region_inside_the_study_area():
    f = config.LIVE_FOCUS
    assert isinstance(f, config.Region)
    # Les Halles / Chatelet cluster
    assert bool(f.contains(48.8636, 2.3426))   # Les Halles - Saint-Eustache
    assert not f.contains(48.845, 2.33)         # south edge of the study area
    # the focus box is wholly inside the collection region
    r = config.REGION
    assert r.min_lat <= f.min_lat and f.max_lat <= r.max_lat
    assert r.min_lon <= f.min_lon and f.max_lon <= r.max_lon


def test_times_are_shown_in_paris_time():
    utc = pd.Timestamp("2026-10-04 19:10", tz="UTC")
    assert config.local(utc).strftime("%H:%M") == "21:10"
    assert config.local(pd.Timestamp("2026-10-04 19:10")).strftime("%H:%M") == "21:10"
    hours = config.local(pd.Series(pd.to_datetime(["2026-10-01 22:30"], utc=True))).dt.hour
    assert hours.tolist() == [0]


def test_a_day_starts_at_midnight_in_paris():
    as_of = pd.Timestamp("2026-10-04 21:30", tz="UTC")           # 23:30 Paris
    assert config.day_start(as_of) == pd.Timestamp("2026-10-03 22:00", tz="UTC")
    after = pd.Timestamp("2026-10-04 22:30", tz="UTC")           # 00:30 Paris
    assert config.day_start(after) == pd.Timestamp("2026-10-04 22:00", tz="UTC")
