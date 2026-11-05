"""
Which arrondissement of Paris a point is in.

The boundaries are the City of Paris open data set "Arrondissements"
(opendata.paris.fr, ODbL), reduced to the twenty outer rings and shipped beside
this module so no page depends on a download. Point-in-polygon is done here, by
ray casting, rather than with a geometry library: twenty simple polygons and a
few hundred stations do not justify a new dependency.
"""

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

BOUNDARY_FILE = Path(__file__).with_name("arrondissements.json")
OUTSIDE = 0          # not in any arrondissement: a suburb, or no coordinates


@lru_cache(maxsize=1)
def boundaries():
    """{arrondissement number: (n, 2) array of lon, lat} for all twenty."""
    raw = json.loads(BOUNDARY_FILE.read_text(encoding="utf-8"))
    return {int(number): np.asarray(ring, dtype=float) for number, ring in raw.items()}


def _inside(lon, lat, ring):
    """Ray casting: a point is inside if a ray to the east crosses the ring an
    odd number of times."""
    x1, y1 = ring[:-1, 0], ring[:-1, 1]
    x2, y2 = ring[1:, 0], ring[1:, 1]
    lat_, lon_ = lat[:, None], lon[:, None]
    straddles = (y1 > lat_) != (y2 > lat_)
    with np.errstate(divide="ignore", invalid="ignore"):
        crossing = x1 + (lat_ - y1) * (x2 - x1) / (y2 - y1)
    return (straddles & (lon_ < crossing)).sum(axis=1) % 2 == 1


def arrondissement_of(lat, lon):
    """The arrondissement number (1-20) of each point, OUTSIDE where there is
    none. Takes any two equal-length sequences; returns an integer array."""
    lat = np.asarray(lat, dtype=float)
    lon = np.asarray(lon, dtype=float)
    found = np.full(lat.shape, OUTSIDE, dtype=int)
    if not lat.size:
        return found
    for number, ring in boundaries().items():
        box = ((lon >= ring[:, 0].min()) & (lon <= ring[:, 0].max())
               & (lat >= ring[:, 1].min()) & (lat <= ring[:, 1].max())
               & (found == OUTSIDE))
        if box.any():
            hit = np.flatnonzero(box)[_inside(lon[box], lat[box], ring)]
            found[hit] = number
    return found


def label(number):
    """"1er", "2e" ... "20e"; "Outside Paris" for OUTSIDE."""
    if number == OUTSIDE:
        return "Outside Paris"
    return "1er" if number == 1 else f"{number}e"


EARTH_RADIUS_M = 6_371_000


def metres(lat1, lon1, lat2, lon2):
    """Great-circle distance in metres (haversine). Works on scalars or arrays."""
    lat1, lon1, lat2, lon2 = (np.radians(np.asarray(v, dtype=float))
                              for v in (lat1, lon1, lat2, lon2))
    a = (np.sin((lat2 - lat1) / 2) ** 2
         + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2)
    return 2 * EARTH_RADIUS_M * np.arcsin(np.sqrt(a))


def walking_order(stops):
    """The stops reordered as a walk: start at the first row, then always go to
    the nearest stop not yet visited. Not the shortest route, but close enough
    for a round of a dozen stations. Adds leg_m, the straight-line metres from
    the previous stop (0 for the first)."""
    if stops.empty:
        return stops.assign(leg_m=pd.Series(dtype=float))
    lat, lon = stops["lat"].to_numpy(float), stops["lon"].to_numpy(float)
    left = list(range(1, len(stops)))
    order, legs = [0], [0.0]
    while left:
        here = order[-1]
        far = metres(lat[here], lon[here], lat[left], lon[left])
        pick = int(np.argmin(far))
        order.append(left.pop(pick))
        legs.append(float(far[pick]))
    return stops.iloc[order].assign(leg_m=np.round(legs).astype(int))
