import pandas as pd
import pytest

from velib import config, loaders

ARCHIVE_SAMPLE = (
    '2020-11-26T12:59Z,35,4,5,Benjamin Godard - Victor Hugo,"48.86598,2.27572",True\n'
    '2020-11-26T12:59Z,20,0,0,Charonne - Robert et Sonia Delauney,"48.85591,2.39257",True\n'
    '2020-11-26T13:14Z,35,0,0,Benjamin Godard - Victor Hugo,"48.86598,2.27572",False\n'
)

LIVE_SAMPLE = (
    "time,station_code,station_id,station_name,station_geo,capacity,"
    "available_mechanical,available_electrical,num_bikes_available,"
    "num_docks_available,dock_gap,is_installed,is_renting,is_returning,last_reported\n"
    '2026-09-25T12:23Z,16107,213688169,Benjamin Godard - Victor Hugo,'
    '"48.86598,2.27572",35,12,5,17,18,0,1,1,1,1790337450\n'
    '2026-09-25T12:23Z,40001,19179944124,Hôpital Mondor,'
    '"48.79892,2.45375",28,0,0,0,16,12,1,0,1,1790337496\n'
)


def write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def test_archive_loader_produces_the_unified_schema(tmp_path):
    path = write(tmp_path, "a.csv", ARCHIVE_SAMPLE)
    frames = list(loaders.load_archive_chunks(path, chunksize=2))
    df = pd.concat(frames, ignore_index=True)
    assert list(df.columns) == list(config.UNIFIED_COLUMNS)
    assert len(df) == 3
    assert (df["source"] == "archive2021").all()


def test_archive_loader_parses_values_correctly(tmp_path):
    path = write(tmp_path, "a.csv", ARCHIVE_SAMPLE)
    df = pd.concat(loaders.load_archive_chunks(path), ignore_index=True)
    first = df.iloc[0]
    assert first["ts"] == pd.Timestamp("2020-11-26T12:59Z")
    assert first["capacity"] == 35
    assert first["mechanical"] == 4
    assert first["ebike"] == 5
    assert first["bikes"] == 9
    assert first["lat"] == pytest.approx(48.86598)
    assert first["lon"] == pytest.approx(2.27572)
    assert bool(first["operative"]) is True
    assert first["station_key"] == "benjamin godard - victor hugo"
    assert pd.isna(first["station_id"])
    assert pd.isna(first["docks_free"])


def test_archive_loader_reads_operative_false(tmp_path):
    path = write(tmp_path, "a.csv", ARCHIVE_SAMPLE)
    df = pd.concat(loaders.load_archive_chunks(path), ignore_index=True)
    assert bool(df.iloc[2]["operative"]) is False


def test_live_loader_produces_the_unified_schema(tmp_path):
    path = write(tmp_path, "live.csv", LIVE_SAMPLE)
    df = loaders.load_live(path)
    assert list(df.columns) == list(config.UNIFIED_COLUMNS)
    assert (df["source"] == "live").all()
    assert df.iloc[0]["docks_free"] == 18
    assert df.iloc[0]["station_id"] == 213688169
    assert df.iloc[0]["bikes"] == 17


def test_live_loader_maps_is_renting_to_operative(tmp_path):
    path = write(tmp_path, "live.csv", LIVE_SAMPLE)
    df = loaders.load_live(path)
    assert bool(df.iloc[0]["operative"]) is True
    assert bool(df.iloc[1]["operative"]) is False  # is_renting = 0


def test_live_loader_deduplicates_repeated_snapshots(tmp_path):
    doubled = LIVE_SAMPLE + LIVE_SAMPLE.split("\n", 1)[1]
    path = write(tmp_path, "live.csv", doubled)
    df = loaders.load_live(path)
    assert len(df) == 2, "same (time, station) must appear once"


def test_kaggle_loader_produces_the_unified_schema(tmp_path):
    raw = pd.DataFrame({
        "ts_utc": [pd.Timestamp("2025-12-02T00:00:49")],
        "tbin_utc": [pd.Timestamp("2025-12-02T00:00:00")],
        "station_id": [6245],
        "bikes": [16],
        "capacity": [27],
        "mechanical": [15],
        "ebike": [1],
        "status": ["OK"],
        "lat": [48.866811],
        "lon": [2.334388],
        "name": ["Ventadour - Opéra"],
        "temp_C": [6.9],
        "precip_mm": [0.0],
        "wind_mps": [4.28],
    })
    path = tmp_path / "k.parquet"
    raw.to_parquet(path)
    df = loaders.load_kaggle(path)
    assert list(df.columns) == list(config.UNIFIED_COLUMNS)
    assert df.iloc[0]["ts"] == pd.Timestamp("2025-12-02T00:00:00Z")
    assert df.iloc[0]["station_key"] == "ventadour - opera"
    assert bool(df.iloc[0]["operative"]) is True
    assert pd.isna(df.iloc[0]["docks_free"])


def _kaggle_frame(rows):
    """rows: (bikes, mechanical, ebike)."""
    n = len(rows)
    return pd.DataFrame({
        "ts_utc": [pd.Timestamp("2025-12-02T00:00:49")] * n,
        "tbin_utc": [pd.Timestamp("2025-12-02T00:00:00")] * n,
        "station_id": list(range(n)),
        "bikes": [r[0] for r in rows],
        "capacity": [30] * n,
        "mechanical": [r[1] for r in rows],
        "ebike": [r[2] for r in rows],
        "status": ["OK"] * n,
        "lat": [48.8] * n, "lon": [2.3] * n,
        "name": [f"S{i}" for i in range(n)],
        "temp_C": [1.0] * n, "precip_mm": [0.0] * n, "wind_mps": [1.0] * n,
    })


def test_kaggle_loader_trusts_the_published_total_over_the_type_split(tmp_path):
    """
    25 of the 4,227 snapshots lost their num_bikes_available_types array, leaving
    mechanical=ebike=0 while the total is non-zero. Deriving bikes from the split
    would invent 35,836 phantom empty stations and push the empty rate from
    2.36% to 2.94%.
    """
    path = tmp_path / "k.parquet"
    _kaggle_frame([(22, 0, 0), (17, 12, 5)]).to_parquet(path)
    df = loaders.load_kaggle(path)
    assert df.iloc[0]["bikes"] == 22, "the total is authoritative"
    assert df.iloc[1]["bikes"] == 17


def test_kaggle_loader_nulls_the_type_split_when_it_contradicts_the_total(tmp_path):
    """Zeroed types must become NA, so fleet-mix charts skip them rather than
    silently counting them as zero mechanical and zero electric."""
    path = tmp_path / "k.parquet"
    _kaggle_frame([(22, 0, 0), (17, 12, 5), (0, 0, 0)]).to_parquet(path)
    df = loaders.load_kaggle(path)
    assert pd.isna(df.iloc[0]["mechanical"]) and pd.isna(df.iloc[0]["ebike"])
    assert df.iloc[1]["mechanical"] == 12 and df.iloc[1]["ebike"] == 5
    # a genuinely empty station has a consistent zero and must be preserved
    assert df.iloc[2]["mechanical"] == 0 and df.iloc[2]["bikes"] == 0


def test_live_loader_trusts_the_published_total(tmp_path):
    path = write(tmp_path, "live.csv", LIVE_SAMPLE)
    df = loaders.load_live(path)
    assert df.iloc[0]["bikes"] == 17  # num_bikes_available, matches 12+5
    assert df.iloc[1]["bikes"] == 0


def test_kaggle_loader_maps_closed_to_not_operative(tmp_path):
    raw = pd.DataFrame({
        "ts_utc": [pd.Timestamp("2025-12-02T00:00:49")],
        "tbin_utc": [pd.Timestamp("2025-12-02T00:00:00")],
        "station_id": [1], "bikes": [0], "capacity": [20],
        "mechanical": [0], "ebike": [0], "status": ["CLOSED"],
        "lat": [48.8], "lon": [2.3], "name": ["X"],
        "temp_C": [1.0], "precip_mm": [0.0], "wind_mps": [1.0],
    })
    path = tmp_path / "k.parquet"
    raw.to_parquet(path)
    df = loaders.load_kaggle(path)
    assert bool(df.iloc[0]["operative"]) is False
