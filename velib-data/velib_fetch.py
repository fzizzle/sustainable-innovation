#!/usr/bin/env python3
"""
Replication of lovasoa/historique-velib-opendata's fetch_data.py, pointed at the
endpoint that is actually live in 2026.

Why this exists
---------------
The upstream archive stopped on 2021-04-09. Its GitHub Action still runs the same
logic, but the host it calls (velib-metropole-opendata.smoove.pro) no longer
resolves, so every run is a no-op. The feed moved to smovengo.cloud. The JSON
schema is otherwise unchanged, so the original parsing still works verbatim.

Two differences from 2021, both handled below:
  * station_information no longer carries `rental_methods`, so the upstream
    `credit_card` column cannot be built. It was never written to the CSV anyway.
  * station_status now carries num_docks_available / is_installed / is_returning,
    which the 2021 schema throws away. Kept in the extended file.

Output
------
historique_stations.csv  exact upstream schema and row format, so rows appended
                         here concatenate directly onto the 2020-2021 archive.
velib_extended.csv       same snapshot plus stationCode, docks, status flags and
                         dock_gap = capacity - bikes - docks (the broken-bike /
                         broken-dock proxy).

Usage:  python3 velib_fetch.py [--outdir DIR]
"""

import argparse
import csv
import json
import os
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

BASE = "https://velib-metropole-opendata.smovengo.cloud/opendata/Velib_Metropole"
UA = "SUSI-student-project/1.0 (ESILV coursework; GBFS polling at 15 min)"
HERE = os.path.dirname(os.path.abspath(__file__))
CA_BUNDLE = os.path.join(HERE, "cacert.pem")

PLAIN_COLS = ["time", "capacity", "available_mechanical", "available_electrical",
              "station_name", "station_geo", "operative"]
EXT_COLS = ["time", "station_code", "station_id", "station_name", "station_geo",
            "capacity", "available_mechanical", "available_electrical",
            "num_bikes_available", "num_docks_available", "dock_gap",
            "is_installed", "is_renting", "is_returning", "last_reported"]


def ssl_context():
    """
    python.org framework builds ship no CA file until you run
    "Install Certificates.command", so verification fails out of the box on this
    Mac. Rather than touch the interpreter, export the macOS system roots once
    into cacert.pem next to this script and verify against those.
    """
    if not os.path.exists(CA_BUNDLE):
        keychains = ["/System/Library/Keychains/SystemRootCertificates.keychain",
                     "/Library/Keychains/System.keychain"]
        pem = b""
        for kc in keychains:
            try:
                pem += subprocess.run(["security", "find-certificate", "-a", "-p", kc],
                                      capture_output=True, timeout=60).stdout
            except (OSError, subprocess.SubprocessError):
                pass
        if b"BEGIN CERTIFICATE" not in pem:
            return ssl.create_default_context()   # non-macOS, or export failed
        with open(CA_BUNDLE, "wb") as f:
            f.write(pem)
    return ssl.create_default_context(cafile=CA_BUNDLE)


CTX = None


def backoff_delays():
    """
    Delays between fetch attempts, in seconds.

    A DNS blip on 2026-09-25T12:38Z cost a snapshot because the old budget was
    1+2+4+8 = 15 s. Snapshots are 15 min apart, so spending up to ~4 min
    recovering is free: it still lands inside the same slot.
    """
    return (2, 5, 15, 30, 60, 120)


def get_json(url, retries=None):
    """GET with backoff. GBFS advertises a 3600 s ttl but refreshes every minute."""
    global CTX
    if CTX is None:
        CTX = ssl_context()
    delays = backoff_delays()
    attempts = len(delays) + 1 if retries is None else retries
    last = None
    for attempt in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=45, context=CTX) as r:
                return json.loads(r.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as e:
            last = e
            if attempt < attempts - 1:
                time.sleep(delays[min(attempt, len(delays) - 1)])
    raise RuntimeError(f"failed to fetch {url}: {last}")


def get_stations():
    """station_information keyed by stationCode. Mirrors upstream get_stations()."""
    out = {}
    for s in get_json(f"{BASE}/station_information.json")["data"]["stations"]:
        out[str(s["stationCode"])] = {
            "station_name": s.get("name"),
            "capacity": s.get("capacity"),
            # upstream format string, kept identical so values match the archive
            "station_geo": "{:.5f},{:.5f}".format(s["lat"], s["lon"]),
            "station_id": s.get("station_id"),
        }
    return out


def get_statuses():
    """station_status rows. Mirrors upstream get_statuses(), incl. the types unpack."""
    rows = []
    for s in get_json(f"{BASE}/station_status.json")["data"]["stations"]:
        # num_bikes_available_types is a list of single-key dicts: [{mechanical:n},{ebike:n}]
        types = {}
        for d in s.get("num_bikes_available_types") or []:
            types.update(d)
        rows.append({
            "station_code": str(s["stationCode"]),
            "available_mechanical": types.get("mechanical", 0),
            "available_electrical": types.get("ebike", 0),
            "num_bikes_available": s.get("num_bikes_available"),
            "num_docks_available": s.get("num_docks_available"),
            "is_installed": s.get("is_installed"),
            "is_renting": s.get("is_renting"),
            "is_returning": s.get("is_returning"),
            "last_reported": s.get("last_reported"),
        })
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--outdir", default=os.path.dirname(os.path.abspath(__file__)))
    args = ap.parse_args()
    os.makedirs(args.outdir, exist_ok=True)

    stations = get_stations()
    statuses = get_statuses()

    # Upstream stamps every row with wall-clock now, not last_reported. Kept, so the
    # time column means the same thing here as in the archive.
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")

    plain_path = os.path.join(args.outdir, "historique_stations.csv")
    ext_path = os.path.join(args.outdir, "velib_extended.csv")
    write_ext_header = not os.path.exists(ext_path)

    matched = unmatched = 0
    with open(plain_path, "a", newline="") as fp, open(ext_path, "a", newline="") as fe:
        wp, we = csv.writer(fp), csv.writer(fe)
        if write_ext_header:
            we.writerow(EXT_COLS)
        for st in statuses:
            info = stations.get(st["station_code"])
            if info is None:          # upstream inner-merges these away
                unmatched += 1
                continue
            matched += 1
            operative = bool(st["is_renting"])
            wp.writerow([now, info["capacity"], st["available_mechanical"],
                         st["available_electrical"], info["station_name"],
                         info["station_geo"], operative])

            cap, bikes, docks = info["capacity"], st["num_bikes_available"], st["num_docks_available"]
            gap = cap - bikes - docks if None not in (cap, bikes, docks) else ""
            we.writerow([now, st["station_code"], info["station_id"], info["station_name"],
                         info["station_geo"], cap, st["available_mechanical"],
                         st["available_electrical"], bikes, docks, gap,
                         st["is_installed"], st["is_renting"], st["is_returning"],
                         st["last_reported"]])

    print(f"{now}  wrote {matched} stations"
          f"{f' ({unmatched} in status but not in information)' if unmatched else ''}"
          f" -> {plain_path}, {ext_path}")


if __name__ == "__main__":
    sys.exit(main())
