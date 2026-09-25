import zipfile

import pandas as pd
import pytest

from velib import build, config

ARCHIVE_SAMPLE = (
    '2020-11-26T12:59Z,10,0,0,Alpha,"48.10000,2.10000",True\n'
    '2020-11-26T12:59Z,10,5,5,Beta,"48.20000,2.20000",True\n'
    '2020-11-26T13:14Z,10,0,0,Alpha,"48.10000,2.10000",True\n'
    '2020-11-26T13:14Z,10,1,0,Beta,"48.20000,2.20000",True\n'
)


@pytest.fixture
def archive_zip(tmp_path):
    csv = tmp_path / config.ARCHIVE_CSV_NAME
    csv.write_text(ARCHIVE_SAMPLE, encoding="utf-8")
    zpath = tmp_path / "stations.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(csv, arcname=config.ARCHIVE_CSV_NAME)
    return zpath


def test_build_archive_parquet_streams_the_zip(archive_zip, tmp_path):
    out = tmp_path / "archive2021.parquet"
    n = build.build_archive_parquet(archive_zip, out, chunksize=2)
    assert n == 4
    assert out.is_file()
    df = pd.read_parquet(out)
    assert list(df.columns) == list(config.UNIFIED_COLUMNS)
    assert len(df) == 4
    assert set(df["station_key"]) == {"alpha", "beta"}


def test_build_archive_parquet_writes_a_stable_schema(archive_zip, tmp_path):
    """Chunk boundaries must not change the written types."""
    import pyarrow.parquet as pq
    out = tmp_path / "a.parquet"
    build.build_archive_parquet(archive_zip, out, chunksize=1)
    assert pq.ParquetFile(out).schema_arrow == config.unified_schema()


def test_aggregate_tables_have_the_expected_shape(tmp_path, monkeypatch):
    unified = pd.DataFrame({
        "ts": pd.to_datetime(["2026-01-01T08:00Z", "2026-01-01T08:00Z",
                              "2026-01-01T09:00Z", "2026-01-01T09:00Z"]),
        "source": "live", "station_key": ["a", "b", "a", "b"],
        "station_id": pd.array([1, 2, 1, 2], dtype="Int64"),
        "station_name": ["A", "B", "A", "B"],
        "lat": [48.1, 48.2, 48.1, 48.2], "lon": [2.1, 2.2, 2.1, 2.2],
        "capacity": pd.array([10, 10, 10, 10], dtype="Int32"),
        "mechanical": pd.array([0, 5, 0, 5], dtype="Int32"),
        "ebike": pd.array([0, 5, 0, 0], dtype="Int32"),
        "bikes": pd.array([0, 10, 0, 5], dtype="Int32"),
        "docks_free": pd.array([10, 0, 10, 5], dtype="Int32"),
        "operative": [True, True, True, True],
    })
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    src = tmp_path / "live.parquet"
    unified.to_parquet(src, index=False)
    monkeypatch.setattr(config, "source_parquet", lambda s: src)
    monkeypatch.setattr(config, "agg_path",
                        lambda kind, s: tmp_path / f"agg_{kind}_{s}.parquet")

    paths = build.build_aggregates("live")
    assert set(paths) == {"timeline", "hourly", "station"}

    station = pd.read_parquet(paths["station"])
    assert set(station.columns) >= {"station_key", "station_name", "lat", "lon",
                                    "obs", "empty_pct", "full_pct", "bad_pct"}
    a = station.set_index("station_key").loc["a"]
    assert a["empty_pct"] == pytest.approx(100.0)

    hourly = pd.read_parquet(paths["hourly"])
    assert set(hourly["hour"]) == {8, 9}

    timeline = pd.read_parquet(paths["timeline"])
    assert len(timeline) == 2


def test_aggregates_ignore_invalid_observations(tmp_path, monkeypatch):
    """An offline station must not count as an empty one."""
    unified = pd.DataFrame({
        "ts": pd.to_datetime(["2026-01-01T08:00Z", "2026-01-01T08:00Z"]),
        "source": "live", "station_key": ["a", "b"],
        "station_id": pd.array([1, 2], dtype="Int64"),
        "station_name": ["A", "B"],
        "lat": [48.1, 48.2], "lon": [2.1, 2.2],
        "capacity": pd.array([10, 10], dtype="Int32"),
        "mechanical": pd.array([0, 0], dtype="Int32"),
        "ebike": pd.array([0, 0], dtype="Int32"),
        "bikes": pd.array([0, 0], dtype="Int32"),
        "docks_free": pd.array([10, 10], dtype="Int32"),
        "operative": [True, False],
    })
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    src = tmp_path / "live.parquet"
    unified.to_parquet(src, index=False)
    monkeypatch.setattr(config, "source_parquet", lambda s: src)
    monkeypatch.setattr(config, "agg_path",
                        lambda kind, s: tmp_path / f"agg_{kind}_{s}.parquet")

    paths = build.build_aggregates("live")
    timeline = pd.read_parquet(paths["timeline"])
    assert timeline.iloc[0]["obs"] == 1, "only the operative station counts"
    station = pd.read_parquet(paths["station"])
    assert set(station["station_key"]) == {"a"}
