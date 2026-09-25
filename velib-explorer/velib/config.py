"""Paths and the one schema every loader must produce."""

from pathlib import Path

import pyarrow as pa

APP_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = APP_ROOT.parent
RAW_DIR = PROJECT_ROOT / "velib-data"
DATA_DIR = APP_ROOT / "data"

# Raw inputs. ARCHIVE_ZIP is placed by the build script; the other two exist already.
ARCHIVE_ZIP = RAW_DIR / "raw" / "stations.zip"
ARCHIVE_CSV_NAME = "historique_stations.csv"
KAGGLE_PARQUET = RAW_DIR / "kaggle_velib_dec2025.parquet"
LIVE_CSV = RAW_DIR / "velib_extended.csv"

ELEVATION_PARQUET = DATA_DIR / "station_elevation.parquet"

SOURCES = ("archive2021", "kaggle2025", "live")

UNIFIED_COLUMNS = (
    "ts",            # tz-aware UTC observation time
    "source",        # one of SOURCES
    "station_key",   # normalised name; the cross-era join key
    "station_id",    # GBFS id, null for archive2021
    "station_name",  # display name as published by that source
    "lat",
    "lon",
    "capacity",
    "mechanical",
    "ebike",
    "bikes",         # mechanical + ebike
    "docks_free",    # null except live
    "operative",
)


def unified_schema() -> pa.Schema:
    return pa.schema([
        ("ts", pa.timestamp("us", tz="UTC")),
        ("source", pa.string()),
        ("station_key", pa.string()),
        ("station_id", pa.int64()),
        ("station_name", pa.string()),
        ("lat", pa.float64()),
        ("lon", pa.float64()),
        ("capacity", pa.int32()),
        ("mechanical", pa.int32()),
        ("ebike", pa.int32()),
        ("bikes", pa.int32()),
        ("docks_free", pa.int32()),
        ("operative", pa.bool_()),
    ])


def source_parquet(source: str) -> Path:
    return DATA_DIR / f"{source}.parquet"


def agg_path(kind: str, source: str) -> Path:
    """kind is one of 'timeline', 'hourly', 'station'."""
    return DATA_DIR / f"agg_{kind}_{source}.parquet"
