"""
GBFS adapters. The only module that knows what the raw JSON looks like.

Paris and Lyon do not speak the same GBFS, and the differences matter:
Paris is v2-style with an epoch last_reported, a [{mechanical:n},{ebike:n}]
type split, and no disabled counts. Lyon is v3 with an ISO last_reported, a
[{vehicle_type_id,count}] split, localised names, and — the reason it is here —
num_vehicles_disabled, which is the ground truth the detector is scored against.
"""

import json
import ssl
import subprocess
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone

import pandas as pd
import pyarrow as pa

from velib import config

UA = "SUSI-student-project/1.0 (ESILV coursework)"
CA_BUNDLE = config.RAW_DIR / "cacert.pem"

SNAPSHOT_COLUMNS = (
    "ts", "city", "station_id", "station_name", "lat", "lon", "capacity",
    "mechanical", "ebike", "bikes", "docks_free",
    "disabled_bikes", "disabled_docks",
    "is_installed", "is_renting", "is_returning", "last_reported",
)

# A last_reported older than this is a sentinel, not a reading.
MAX_REPORT_AGE_DAYS = 30


def snapshot_schema():
    return pa.schema([
        ("ts", pa.timestamp("us", tz="UTC")),
        ("city", pa.string()),
        ("station_id", pa.string()),
        ("station_name", pa.string()),
        ("lat", pa.float64()),
        ("lon", pa.float64()),
        ("capacity", pa.int32()),
        ("mechanical", pa.int32()),
        ("ebike", pa.int32()),
        ("bikes", pa.int32()),
        ("docks_free", pa.int32()),
        ("disabled_bikes", pa.int32()),
        ("disabled_docks", pa.int32()),
        ("is_installed", pa.bool_()),
        ("is_renting", pa.bool_()),
        ("is_returning", pa.bool_()),
        ("last_reported", pa.timestamp("us", tz="UTC")),
    ])


_CTX = None


def _ssl_context():
    """Same approach as velib.elevation: use the exported macOS keychain bundle."""
    global _CTX
    if _CTX is not None:
        return _CTX
    if not CA_BUNDLE.is_file():
        pem = b""
        for keychain in ("/System/Library/Keychains/SystemRootCertificates.keychain",
                         "/Library/Keychains/System.keychain"):
            try:
                pem += subprocess.run(
                    ["security", "find-certificate", "-a", "-p", keychain],
                    capture_output=True, timeout=60).stdout
            except (OSError, subprocess.SubprocessError):
                pass
        if b"BEGIN CERTIFICATE" in pem:
            CA_BUNDLE.parent.mkdir(parents=True, exist_ok=True)
            CA_BUNDLE.write_bytes(pem)
    _CTX = (ssl.create_default_context(cafile=str(CA_BUNDLE))
            if CA_BUNDLE.is_file() else ssl.create_default_context())
    return _CTX


def _default_opener(url, timeout=45):
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    return urllib.request.urlopen(request, timeout=timeout, context=_ssl_context())


def _get(url, opener=None):
    opener = opener or _default_opener
    with opener(url, timeout=45) as response:
        return json.loads(response.read().decode("utf-8"))


def _clean_reported(series, now):
    """Drop sentinel timestamps: a reading 30 days old is not a reading."""
    cutoff = pd.Timestamp(now) - pd.Timedelta(days=MAX_REPORT_AGE_DAYS)
    return series.where(series >= cutoff)


def _finish(frame, city, now):
    frame = frame.copy()
    frame["city"] = city
    frame["ts"] = pd.Timestamp(now)
    frame["station_id"] = frame["station_id"].astype(str)
    frame["station_name"] = frame["station_name"].fillna("").astype(str)
    for column in ("capacity", "mechanical", "ebike", "bikes", "docks_free",
                   "disabled_bikes", "disabled_docks"):
        frame[column] = frame[column].astype("Int32")
    for column in ("is_installed", "is_renting", "is_returning"):
        frame[column] = frame[column].fillna(False).astype(bool)
    frame["last_reported"] = _clean_reported(frame["last_reported"], now)
    return frame[list(SNAPSHOT_COLUMNS)]


def parse_paris(information, status, now):
    info = {}
    for station in information["data"]["stations"]:
        info[str(station["stationCode"])] = {
            "station_name": station.get("name"),
            "lat": station.get("lat"),
            "lon": station.get("lon"),
            "capacity": station.get("capacity"),
        }
    rows = []
    for station in status["data"]["stations"]:
        key = str(station["stationCode"])
        meta = info.get(key)
        if meta is None:          # in status but not information: unusable
            continue
        types = {}
        for entry in station.get("num_bikes_available_types") or []:
            types.update(entry)
        bikes = station.get("num_bikes_available")
        mechanical = types.get("mechanical")
        ebike = types.get("ebike")
        # The split is lost in some snapshots while the total survives; the total
        # wins and the split goes null rather than a misleading zero.
        if (mechanical or 0) + (ebike or 0) == 0 and (bikes or 0) > 0:
            mechanical = ebike = None
        rows.append({
            "station_id": key, **meta,
            "mechanical": mechanical, "ebike": ebike, "bikes": bikes,
            "docks_free": station.get("num_docks_available"),
            "disabled_bikes": None, "disabled_docks": None,   # Velib publishes none
            "is_installed": bool(station.get("is_installed")),
            "is_renting": bool(station.get("is_renting")),
            "is_returning": bool(station.get("is_returning")),
            "last_reported": pd.to_datetime(station.get("last_reported"),
                                            unit="s", utc=True, errors="coerce"),
        })
    return _finish(pd.DataFrame(rows), "paris", now)


def _lyon_name(value):
    """v3 names are [{'text':..,'language':..}]; prefer French, else the first."""
    if isinstance(value, str):
        return value
    if isinstance(value, list) and value:
        for entry in value:
            if entry.get("language", "").startswith("fr"):
                return entry.get("text", "")
        return value[0].get("text", "")
    return ""


def parse_lyon(information, status, now):
    info = {}
    for station in information["data"]["stations"]:
        info[str(station["station_id"])] = {
            "station_name": _lyon_name(station.get("name")),
            "lat": station.get("lat"),
            "lon": station.get("lon"),
            "capacity": station.get("capacity"),
        }
    rows = []
    for station in status["data"]["stations"]:
        key = str(station["station_id"])
        meta = info.get(key)
        if meta is None:
            continue
        types = {}
        for entry in station.get("vehicle_types_available") or []:
            types[entry.get("vehicle_type_id")] = entry.get("count")
        rows.append({
            "station_id": key, **meta,
            "mechanical": types.get("mechanical"),
            # Lyon says 'electrical'; one name downstream.
            "ebike": types.get("electrical", types.get("ebike")),
            "bikes": station.get("num_vehicles_available"),
            "docks_free": station.get("num_docks_available"),
            "disabled_bikes": station.get("num_vehicles_disabled"),
            "disabled_docks": station.get("num_docks_disabled"),
            "is_installed": bool(station.get("is_installed")),
            "is_renting": bool(station.get("is_renting")),
            "is_returning": bool(station.get("is_returning")),
            "last_reported": pd.to_datetime(station.get("last_reported"),
                                            utc=True, errors="coerce"),
        })
    return _finish(pd.DataFrame(rows), "lyon", now)


@dataclass(frozen=True)
class CityFeed:
    name: str
    information_url: str
    status_url: str
    parser: object
    has_labels: bool
    restrict_to_region: bool


CITIES = {
    "paris": CityFeed(
        "paris",
        "https://velib-metropole-opendata.smovengo.cloud/opendata/Velib_Metropole/station_information.json",
        "https://velib-metropole-opendata.smovengo.cloud/opendata/Velib_Metropole/station_status.json",
        parse_paris, False, True),
    "lyon": CityFeed(
        "lyon",
        "https://api.cyclocity.fr/contracts/lyon/gbfs/v3/station_information.json",
        "https://api.cyclocity.fr/contracts/lyon/gbfs/v3/station_status.json",
        parse_lyon, True, False),
}


def fetch_snapshot(city, now=None, opener=None):
    """Fetch both feeds for one city and return one snapshot frame."""
    feed = CITIES[city]
    now = now or datetime.now(timezone.utc)
    information = _get(feed.information_url, opener)
    status = _get(feed.status_url, opener)
    frame = feed.parser(information, status, now)
    if feed.restrict_to_region and config.REGION is not None:
        frame = config.REGION.clip(frame).reset_index(drop=True)
    return frame
