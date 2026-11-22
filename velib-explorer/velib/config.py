"""Paths and the one schema every loader must produce."""

from pathlib import Path
from typing import NamedTuple

import pandas as pd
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
# The look picked in the sidebar. A file, not session state, so it survives a
# browser refresh and an app restart.
THEME_FILE = DATA_DIR / "theme.txt"

# Data is stored in UTC; everything a person reads is in Paris time, and a day
# runs from midnight to midnight in Paris.
TZ = "Europe/Paris"


def local(times):
    """A timestamp, a Series of them or an index, in Paris time. Naive values
    are taken to be UTC, as the collector writes them."""
    if isinstance(times, pd.Series):
        times = pd.to_datetime(times)
        if times.dt.tz is None:
            times = times.dt.tz_localize("UTC")
        return times.dt.tz_convert(TZ)
    if isinstance(times, pd.Index):
        times = pd.DatetimeIndex(times)
        return (times.tz_localize("UTC") if times.tz is None else times).tz_convert(TZ)
    times = pd.Timestamp(times)
    return (times.tz_localize("UTC") if times.tz is None else times).tz_convert(TZ)


def day_start(as_of):
    """Midnight in Paris at the start of as_of's day, in as_of's own zone."""
    as_of = pd.Timestamp(as_of)
    midnight = local(as_of).normalize()
    return midnight.tz_convert("UTC").tz_localize(None) if as_of.tz is None \
        else midnight.tz_convert(as_of.tz)


# Polls further apart than this count as a break in collection rather than a
# continuous observation: rebalancing caps poll duration here, and the detector
# restarts persistence runs across a break.
MAX_POLL_MINUTES = 5.0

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


class Region(NamedTuple):
    """An inclusive lat/lon bounding box, and the operations that clip to it."""

    name: str
    min_lat: float
    max_lat: float
    min_lon: float
    max_lon: float

    def contains(self, lat, lon):
        """Membership test. Works on scalars (-> bool) and pandas Series
        (-> boolean Series), so it drives both a single check and a vectorised
        clip. NaN coordinates compare False and so are excluded."""
        return ((lat >= self.min_lat) & (lat <= self.max_lat)
                & (lon >= self.min_lon) & (lon <= self.max_lon))

    def clip(self, frame, lat="lat", lon="lon"):
        """Return only the rows of `frame` whose (lat, lon) fall inside the box."""
        return frame[self.contains(frame[lat], frame[lon])]


# The study area. Every Paris source (live detector + all three explorer sources)
# is clipped to this box to keep the data manageable; it covers the dense,
# highest-traffic core of Paris (roughly arrondissements 1-11: Chatelet, Marais,
# Republique, Bastille, the big rail stations). Lyon is the detector's validation
# set and is never clipped. Set REGION = None to collect the whole metropole.
REGION = Region("central-paris", min_lat=48.845, max_lat=48.875,
                min_lon=2.320, max_lon=2.400)

# Proof-of-concept focus for the live broken-bike map: the Les Halles / Chatelet
# / Sentier cluster, the densest, highest-churn corner of the collected network
# (45 of the ~292 stations). The poller still collects the whole REGION; this
# only narrows what the live map draws. Move the box to relocate the POC.
LIVE_FOCUS = Region("les-halles", min_lat=48.860, max_lat=48.872,
                    min_lon=2.338, max_lon=2.356)
