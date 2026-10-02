"""
Turn raw sources into the Parquet the app reads.

Run once after a fresh checkout, and again whenever you want the live log's
aggregates refreshed:

    python3 -m velib.build                 # everything
    python3 -m velib.build --source live   # just the live log
    python3 -m velib.build --skip-archive  # skip the slow 818 MB conversion
"""

import argparse
import shutil
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from velib import config, geo, loaders, metrics, poller

ARCHIVE_URL = ("https://github.com/lovasoa/historique-velib-opendata"
               "/releases/download/new/stations.zip")
ARCHIVE_SHA256 = "ccdb67732d0cd69f5611d9c070c03d7f5fb3b0e272fc9f31632cdaaab1e7a01c"


def _restrict(frame):
    """Clip a unified frame to the study region (config.REGION); no-op if unset."""
    return config.REGION.clip(frame) if config.REGION is not None else frame


def ensure_archive_zip(search_dirs=None):
    """
    Return a path to stations.zip, fetching it if needed.

    The upstream README's 'latest' URL is dead; only the 'new' tag asset survives.
    """
    if config.ARCHIVE_ZIP.is_file():
        return config.ARCHIVE_ZIP
    config.ARCHIVE_ZIP.parent.mkdir(parents=True, exist_ok=True)
    for directory in (search_dirs or []):
        candidate = Path(directory) / "stations.zip"
        if candidate.is_file():
            shutil.copy2(candidate, config.ARCHIVE_ZIP)
            return config.ARCHIVE_ZIP
    print(f"downloading {ARCHIVE_URL} (236 MB) ...")
    urllib.request.urlretrieve(ARCHIVE_URL, config.ARCHIVE_ZIP)
    return config.ARCHIVE_ZIP


def build_archive_parquet(zip_path, out_path, chunksize=1_000_000):
    """Stream the headerless CSV inside the zip into one Parquet file."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    schema = config.unified_schema()
    written = 0
    writer = None
    try:
        with zipfile.ZipFile(zip_path) as archive:
            with archive.open(config.ARCHIVE_CSV_NAME) as handle:
                for chunk in loaders.load_archive_chunks(handle, chunksize=chunksize):
                    chunk = _restrict(chunk)
                    if chunk.empty:
                        continue
                    table = pa.Table.from_pandas(chunk, schema=schema,
                                                 preserve_index=False)
                    if writer is None:
                        writer = pq.ParquetWriter(out_path, schema,
                                                  compression="zstd")
                    writer.write_table(table)
                    written += len(chunk)
                    print(f"  {written:,} rows", end="\r")
    finally:
        if writer is not None:
            writer.close()
    print(f"  {written:,} rows written to {out_path}")
    return written


def build_source_parquet(source):
    """Write the unified Parquet for one source and return its path."""
    out = config.source_parquet(source)
    out.parent.mkdir(parents=True, exist_ok=True)
    if source == "archive2021":
        build_archive_parquet(ensure_archive_zip(), out)
    elif source == "kaggle2025":
        _restrict(loaders.load_kaggle(config.KAGGLE_PARQUET)).to_parquet(
            out, index=False, compression="zstd")
    elif source == "live":
        # The old 15-minute log if this machine has it; otherwise what our own
        # collector has gathered here.
        frame = (loaders.load_live(config.LIVE_CSV) if config.LIVE_CSV.is_file()
                 else loaders.load_collected(poller.load_snapshots("paris")))
        _restrict(frame).to_parquet(out, index=False, compression="zstd")
    else:
        raise ValueError(f"unknown source {source!r}")
    return out


def build_aggregates(source):
    """
    Reduce one source's unified Parquet to the three small tables the pages read.

    Done row group by row group so the 11M-row archive never lands in memory
    whole. The timeline and hourly tables are split by arrondissement (`arr`, 0
    for a station outside Paris) so the pages can filter by it; the whole network
    is those rows added back together, weighted by `obs`.
    """
    src = config.source_parquet(source)
    parquet = pq.ParquetFile(src)
    timeline_parts, hourly_parts, station_parts = [], [], []

    for i in range(parquet.num_row_groups):
        chunk = metrics.add_flags(parquet.read_row_group(i).to_pandas())
        valid = chunk[chunk["valid"]]
        if valid.empty:
            continue
        # Locate each distinct position once, not each of a million rows.
        places = valid[["lat", "lon"]].drop_duplicates()
        places = places.assign(arr=geo.arrondissement_of(places["lat"], places["lon"]))
        valid = valid.merge(places, on=["lat", "lon"], how="left")
        timeline_parts.append(valid.groupby(["ts", "arr"])[["empty", "full_proxy"]]
                              .agg(["sum", "size"]))
        hourly_parts.append(
            valid.groupby([valid["ts"].dt.hour, "arr"])[["empty", "full_proxy"]]
            .agg(["sum", "size"]))
        station_parts.append(valid.groupby("station_key").agg(
            station_name=("station_name", "first"),
            lat=("lat", "first"), lon=("lon", "first"), arr=("arr", "first"),
            capacity=("capacity", "max"),
            obs=("valid", "size"),
            empty_n=("empty", "sum"), full_n=("full_proxy", "sum"),
        ))

    if not station_parts:
        raise RuntimeError(f"{source} produced no valid observations")

    def collapse(parts, index_name):
        combined = pd.concat(parts)
        summed = combined.groupby(level=[0, 1]).sum()
        obs = summed[("empty", "size")]
        out = pd.DataFrame({
            "obs": obs,
            "empty_pct": summed[("empty", "sum")] / obs * 100,
            "full_pct": summed[("full_proxy", "sum")] / obs * 100,
        })
        out.index.names = [index_name, "arr"]
        return out.reset_index()

    timeline = collapse(timeline_parts, "ts")
    hourly = collapse(hourly_parts, "hour")

    stations = pd.concat(station_parts).groupby(level=0).agg({
        "station_name": "first", "lat": "first", "lon": "first", "arr": "first",
        "capacity": "max", "obs": "sum", "empty_n": "sum", "full_n": "sum",
    })
    stations["empty_pct"] = stations["empty_n"] / stations["obs"] * 100
    stations["full_pct"] = stations["full_n"] / stations["obs"] * 100
    stations["bad_pct"] = stations["empty_pct"] + stations["full_pct"]
    stations = (stations.drop(columns=["empty_n", "full_n"])
                .reset_index()
                .sort_values("bad_pct", ascending=False))

    paths = {"timeline": config.agg_path("timeline", source),
             "hourly": config.agg_path("hourly", source),
             "station": config.agg_path("station", source)}
    for frame, key in ((timeline, "timeline"), (hourly, "hourly"),
                       (stations, "station")):
        paths[key].parent.mkdir(parents=True, exist_ok=True)
        frame.to_parquet(paths[key], index=False)
    return paths


def missing_input(source):
    """The raw file a source cannot be built without, if it is not here; None
    when the source can be built. The archive is never missing: it downloads."""
    if source == "kaggle2025" and not config.KAGGLE_PARQUET.is_file():
        return config.KAGGLE_PARQUET
    if (source == "live" and not config.LIVE_CSV.is_file()
            and poller.load_snapshots("paris").empty):
        return config.LIVE_CSV
    return None


def build_all(sources=None, skip_archive=False):
    """Build every source that can be built here; return the ones that were."""
    built = []
    for source in (sources or config.SOURCES):
        if skip_archive and source == "archive2021":
            print(f"skipping {source}")
            continue
        missing = missing_input(source)
        if missing is not None:
            print(f"skipping {source}: {missing} not found")
            continue
        print(f"building {source} ...")
        build_source_parquet(source)
        build_aggregates(source)
        built.append(source)
        print(f"  done {source}")
    return built


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", choices=config.SOURCES)
    parser.add_argument("--skip-archive", action="store_true")
    args = parser.parse_args()
    build_all([args.source] if args.source else None, args.skip_archive)


if __name__ == "__main__":
    main()
