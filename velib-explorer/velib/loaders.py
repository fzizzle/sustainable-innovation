"""
Raw source formats in, one unified schema out.

Each loader is responsible for exactly one raw format and returns a DataFrame
whose columns are config.UNIFIED_COLUMNS in order. No loader computes a metric.
"""

import pandas as pd

from velib import config
from velib.naming import normalize_name

ARCHIVE_CSV_COLUMNS = (
    "time", "capacity", "available_mechanical", "available_electrical",
    "station_name", "station_geo", "operative",
)


def _finish(df, source):
    """
    Coerce to the unified schema, in order, with the agreed dtypes.

    `bikes` is taken from the caller when the source publishes its own total, and
    derived from the type split only when it does not. The two disagree in real
    data: see load_kaggle.
    """
    df = df.copy()
    df["source"] = source
    if "bikes" not in df.columns:
        df["bikes"] = df["mechanical"].fillna(0) + df["ebike"].fillna(0)
    for col in ("capacity", "mechanical", "ebike", "bikes", "docks_free"):
        df[col] = df[col].astype("Int32")
    df["station_id"] = df["station_id"].astype("Int64")
    df["operative"] = df["operative"].astype("boolean")
    df["lat"] = df["lat"].astype("float64")
    df["lon"] = df["lon"].astype("float64")
    df["station_key"] = df["station_name"].map(normalize_name)
    return df[list(config.UNIFIED_COLUMNS)]


def _split_geo(series):
    """'48.86598,2.27572' -> (lat, lon) as floats."""
    parts = series.astype("string").str.split(",", n=1, expand=True)
    return parts[0].astype("float64"), parts[1].astype("float64")


def load_archive_chunks(csv_path, chunksize=1_000_000):
    """
    Yield unified chunks from the headerless 2020-21 archive CSV.

    Chunked because the file is 818 MB / 11M rows. The caller decides whether to
    concatenate (tests) or stream to Parquet (the build script). Accepts a path or
    an open binary file object, so the build can read straight out of the zip.
    """
    reader = pd.read_csv(
        csv_path, names=ARCHIVE_CSV_COLUMNS, header=None, chunksize=chunksize,
        dtype={
            "capacity": "Int32", "available_mechanical": "Int32",
            "available_electrical": "Int32", "station_name": "string",
            "station_geo": "string", "operative": "string",
        },
    )
    for chunk in reader:
        lat, lon = _split_geo(chunk["station_geo"])
        out = pd.DataFrame({
            "ts": pd.to_datetime(chunk["time"], format="%Y-%m-%dT%H:%MZ",
                                 utc=True, errors="coerce"),
            "station_id": pd.Series([pd.NA] * len(chunk), dtype="Int64",
                                    index=chunk.index),
            "station_name": chunk["station_name"],
            "lat": lat,
            "lon": lon,
            "capacity": chunk["capacity"],
            "mechanical": chunk["available_mechanical"],
            "ebike": chunk["available_electrical"],
            "docks_free": pd.Series([pd.NA] * len(chunk), dtype="Int32",
                                    index=chunk.index),
            "operative": chunk["operative"].str.strip().str.lower().eq("true"),
        })
        yield _finish(out.dropna(subset=["ts"]), "archive2021")


def load_kaggle(parquet_path):
    """
    Load the December 2025 Kaggle parquet. tbin_utc is the 5-minute bin.

    Data-quality fix: in 25 of the 4,227 snapshots the whole network lost its
    num_bikes_available_types array, leaving mechanical = ebike = 0 while the
    published total is non-zero (35,836 rows, 0.56%). The reverse never happens.
    So the total is authoritative and the split is nulled for those rows; deriving
    bikes from the split instead would invent 35,836 empty stations and report the
    empty rate as 2.94% rather than the true 2.36%.
    """
    raw = pd.read_parquet(parquet_path, columns=[
        "tbin_utc", "station_id", "bikes", "capacity", "mechanical", "ebike",
        "status", "lat", "lon", "name",
    ])
    split_lost = (raw["mechanical"] + raw["ebike"] == 0) & (raw["bikes"] > 0)
    out = pd.DataFrame({
        "ts": pd.to_datetime(raw["tbin_utc"], utc=True),
        "station_id": raw["station_id"],
        "station_name": raw["name"].astype("string"),
        "lat": raw["lat"],
        "lon": raw["lon"],
        "capacity": raw["capacity"],
        "mechanical": raw["mechanical"].astype("Int32").mask(split_lost),
        "ebike": raw["ebike"].astype("Int32").mask(split_lost),
        "bikes": raw["bikes"],
        "docks_free": pd.Series([pd.NA] * len(raw), dtype="Int32",
                                index=raw.index),
        "operative": raw["status"].astype("string").str.upper().eq("OK"),
    })
    return _finish(out, "kaggle2025")


def load_live(csv_path):
    """
    Load the growing live log written by velib-data/velib_fetch.py.

    Duplicates are possible: two runs inside the same minute share a timestamp,
    which happened on the first day. (time, station) is the natural key.
    """
    raw = pd.read_csv(csv_path)
    raw = raw.drop_duplicates(subset=["time", "station_code"], keep="first")
    lat, lon = _split_geo(raw["station_geo"])
    out = pd.DataFrame({
        "ts": pd.to_datetime(raw["time"], format="%Y-%m-%dT%H:%MZ", utc=True,
                             errors="coerce"),
        "station_id": raw["station_id"],
        "station_name": raw["station_name"].astype("string"),
        "lat": lat,
        "lon": lon,
        "capacity": raw["capacity"],
        "mechanical": raw["available_mechanical"],
        "ebike": raw["available_electrical"],
        "bikes": raw["num_bikes_available"],
        "docks_free": raw["num_docks_available"],
        "operative": raw["is_renting"].fillna(0).astype(int).eq(1),
    })
    return _finish(out.dropna(subset=["ts"]), "live")


def load_collected(snapshots):
    """
    Our own collector's Paris snapshots (velib.poller) as the `live` source.

    The same feed the old 15-minute logger read, polled once a minute. Other
    cities the collector also polls are left out: the record is about Paris.
    """
    paris = snapshots[snapshots["city"] == "paris"]
    out = pd.DataFrame({
        "ts": paris["ts"],
        "station_id": pd.to_numeric(paris["station_id"], errors="coerce"),
        "station_name": paris["station_name"].astype("string"),
        "lat": paris["lat"],
        "lon": paris["lon"],
        "capacity": paris["capacity"],
        "mechanical": paris["mechanical"],
        "ebike": paris["ebike"],
        "bikes": paris["bikes"],
        "docks_free": paris["docks_free"],
        "operative": paris["is_renting"].astype(bool),
    })
    return _finish(out, "live")
