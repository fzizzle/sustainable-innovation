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
