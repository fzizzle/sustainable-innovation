import pyarrow as pa

from velib import config


def test_paths_point_at_the_real_project_layout():
    assert config.APP_ROOT.name == "velib-explorer"
    assert config.RAW_DIR.name == "velib-data"
    assert config.RAW_DIR.is_dir(), "the collector directory must exist"
    assert config.DATA_DIR == config.APP_ROOT / "data"


def test_raw_inputs_that_must_already_exist():
    assert config.KAGGLE_PARQUET.is_file()
    assert config.LIVE_CSV.is_file()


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
