import zipfile

import pandas as pd
import pytest

from velib import build, config

ARCHIVE_SAMPLE = (
    '2020-11-26T12:59Z,10,0,0,Alpha,"48.85000,2.33000",True\n'
    '2020-11-26T12:59Z,10,5,5,Beta,"48.86000,2.35000",True\n'
    '2020-11-26T13:14Z,10,0,0,Alpha,"48.85000,2.33000",True\n'
    '2020-11-26T13:14Z,10,1,0,Beta,"48.86000,2.35000",True\n'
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
    assert len(timeline) == 2                 # both test stations are outside Paris
    assert set(timeline["arr"]) == {0}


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


def test_build_archive_parquet_drops_out_of_region_rows(tmp_path):
    sample = (
        '2020-11-26T12:59Z,10,1,0,Inside,"48.85000,2.33000",True\n'   # in the box
        '2020-11-26T12:59Z,10,1,0,Outside,"48.20000,2.20000",True\n'  # far south-west
    )
    csv = tmp_path / config.ARCHIVE_CSV_NAME
    csv.write_text(sample, encoding="utf-8")
    zpath = tmp_path / "stations.zip"
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(csv, arcname=config.ARCHIVE_CSV_NAME)

    out = tmp_path / "archive2021.parquet"
    n = build.build_archive_parquet(zpath, out, chunksize=1)
    assert n == 1, "only the in-region station is written"
    df = pd.read_parquet(out)
    assert set(df["station_key"]) == {"inside"}


def test_build_source_parquet_clips_live_to_region(tmp_path, monkeypatch):
    live_csv = tmp_path / "velib_extended.csv"
    live_csv.write_text(
        "time,station_code,station_id,station_name,station_geo,capacity,"
        "available_mechanical,available_electrical,num_bikes_available,"
        "num_docks_available,dock_gap,is_installed,is_renting,is_returning,"
        "last_reported\n"
        '2026-09-25T12:23Z,6003,1,Saint-Sulpice,"48.85165,2.33081",20,'
        "5,5,10,10,0,1,1,1,1790337450\n"
        '2026-09-25T12:23Z,40001,2,Hopital Mondor,"48.79892,2.45375",28,'
        "0,0,0,16,12,1,0,1,1790337496\n",
        encoding="utf-8",
    )
    out = tmp_path / "live.parquet"
    monkeypatch.setattr(config, "LIVE_CSV", live_csv)
    monkeypatch.setattr(config, "source_parquet", lambda s: out)

    build.build_source_parquet("live")
    df = pd.read_parquet(out)
    assert set(df["station_id"]) == {1}, "only the in-region station survives"


def _snapshots(rows):
    from velib import feeds
    return pd.DataFrame([{
        "ts": pd.Timestamp(ts), "city": city, "station_id": station_id,
        "station_name": name, "lat": lat, "lon": lon, "capacity": 20,
        "mechanical": 4, "ebike": 3, "bikes": 7, "docks_free": 11,
        "disabled_bikes": None, "disabled_docks": None, "is_installed": True,
        "is_renting": renting, "is_returning": True,
        "last_reported": pd.Timestamp(ts),
    } for ts, city, station_id, name, lat, lon, renting in rows],
        columns=list(feeds.SNAPSHOT_COLUMNS))


def test_collected_snapshots_load_as_the_live_source():
    from velib import loaders
    out = loaders.load_collected(_snapshots([
        ("2026-10-01T10:00Z", "paris", "213688169", "Saint-Sulpice", 48.85165, 2.33081, True),
        ("2026-10-01T10:00Z", "paris", "99", "Closed", 48.85, 2.33, False),
        ("2026-10-01T10:00Z", "lyon", "7", "Bellecour", 45.757, 4.832, True),
    ]))
    assert list(out.columns) == list(config.UNIFIED_COLUMNS)
    assert set(out["source"]) == {"live"}
    assert set(out["station_name"]) == {"Saint-Sulpice", "Closed"}      # Paris only
    row = out[out["station_name"] == "Saint-Sulpice"].iloc[0]
    assert (row["station_id"], row["bikes"], row["docks_free"], row["capacity"]) == (
        213688169, 7, 11, 20)
    assert bool(row["operative"]) is True
    assert bool(out[out["station_name"] == "Closed"].iloc[0]["operative"]) is False


def test_live_is_built_from_the_collector_when_the_old_log_is_absent(tmp_path, monkeypatch):
    from velib import poller
    out = tmp_path / "live.parquet"
    monkeypatch.setattr(config, "LIVE_CSV", tmp_path / "no-such.csv")
    monkeypatch.setattr(config, "source_parquet", lambda s: out)
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path / "snapshots")
    poller.append_snapshot(_snapshots([
        ("2026-10-01T10:00Z", "paris", "1", "Saint-Sulpice", 48.85165, 2.33081, True),
        ("2026-10-01T10:00Z", "paris", "2", "Hopital Mondor", 48.79892, 2.45375, True),
    ]))
    build.build_source_parquet("live")
    df = pd.read_parquet(out)
    assert set(df["station_name"]) == {"Saint-Sulpice"}, "clipped to the study region"


def test_a_source_whose_raw_data_is_missing_is_skipped_not_fatal(tmp_path, monkeypatch, capsys):
    from velib import poller
    monkeypatch.setattr(config, "KAGGLE_PARQUET", tmp_path / "no-such.parquet")
    monkeypatch.setattr(config, "LIVE_CSV", tmp_path / "no-such.csv")
    monkeypatch.setattr(poller, "SNAPSHOT_DIR", tmp_path / "snapshots")
    assert build.missing_input("kaggle2025") == tmp_path / "no-such.parquet"
    assert build.missing_input("live") == tmp_path / "no-such.csv"
    assert build.missing_input("archive2021") is None       # it can be downloaded
    built = build.build_all(["kaggle2025", "live"])
    assert built == []
    assert "skipping kaggle2025" in capsys.readouterr().out


def _unified_two_arrondissements():
    """Louvre (1er) is always empty; Panthéon (5e) never is. Two polls."""
    return pd.DataFrame({
        "ts": pd.to_datetime(["2026-01-01T08:00Z", "2026-01-01T08:00Z",
                              "2026-01-01T09:00Z", "2026-01-01T09:00Z"]),
        "source": "live", "station_key": ["louvre", "pantheon"] * 2,
        "station_id": pd.array([1, 2, 1, 2], dtype="Int64"),
        "station_name": ["Louvre", "Panthéon"] * 2,
        "lat": [48.8611, 48.8462] * 2, "lon": [2.3358, 2.3461] * 2,
        "capacity": pd.array([10] * 4, dtype="Int32"),
        "mechanical": pd.array([0, 5, 0, 5], dtype="Int32"),
        "ebike": pd.array([0, 0, 0, 0], dtype="Int32"),
        "bikes": pd.array([0, 5, 0, 5], dtype="Int32"),
        "docks_free": pd.array([10, 5, 10, 5], dtype="Int32"),
        "operative": [True] * 4,
    })


def test_aggregates_are_split_by_arrondissement(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    src = tmp_path / "live.parquet"
    _unified_two_arrondissements().to_parquet(src, index=False)
    monkeypatch.setattr(config, "source_parquet", lambda s: src)
    monkeypatch.setattr(config, "agg_path",
                        lambda kind, s: tmp_path / f"agg_{kind}_{s}.parquet")
    paths = build.build_aggregates("live")

    station = pd.read_parquet(paths["station"]).set_index("station_key")
    assert station.loc["louvre", "arr"] == 1 and station.loc["pantheon", "arr"] == 5

    timeline = pd.read_parquet(paths["timeline"])
    assert list(timeline.columns) == ["ts", "arr", "obs", "empty_pct", "full_pct"]
    assert len(timeline) == 4                                  # 2 polls x 2 arrondissements
    by_arr = timeline.groupby("arr")["empty_pct"].mean()
    assert by_arr[1] == pytest.approx(100.0) and by_arr[5] == pytest.approx(0.0)

    hourly = pd.read_parquet(paths["hourly"])
    assert list(hourly.columns) == ["hour", "arr", "obs", "empty_pct", "full_pct"]
    assert set(zip(hourly["hour"], hourly["arr"])) == {(8, 1), (8, 5), (9, 1), (9, 5)}
