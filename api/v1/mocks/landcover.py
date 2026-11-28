"""Deterministic fake land cover: hashed 2 km patches, urban around Vilnius.

TODO(real): sample the CORINE CLC2018 raster (cached GeoTIFF under data/rasters).
"""

from __future__ import annotations

import numpy as np
import shapely
from shapely.geometry.base import BaseGeometry

from api.v1.services import geo
from api.v1.services.landcover import CLASSES

PATCH_M = 2000.0
# rural mix, roughly Lithuania-like: forest, agricultural, wetland, urban, water, other
RURAL_P = np.array([0.33, 0.48, 0.06, 0.04, 0.03, 0.06])
URBAN_P = np.array([0.10, 0.15, 0.01, 0.68, 0.02, 0.04])
VILNIUS = (25.280, 54.687)
VILNIUS_RADIUS_KM = 9.0


def _hash01(ix: np.ndarray, iy: np.ndarray) -> np.ndarray:
    """Stable uniform [0, 1) per integer cell (splitmix64)."""
    z = (ix.astype(np.uint64) * np.uint64(0x9E3779B97F4A7C15)) ^ (
        iy.astype(np.uint64) * np.uint64(0xBF58476D1CE4E5B9)
    )
    z = (z ^ (z >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    z = (z ^ (z >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
    z = z ^ (z >> np.uint64(31))
    return (z >> np.uint64(11)).astype(float) / float(1 << 53)


def class_at(lon, lat) -> np.ndarray:
    lon, lat = np.atleast_1d(np.asarray(lon, float)), np.atleast_1d(np.asarray(lat, float))
    x, y = geo.xy(lon, lat)
    with np.errstate(over="ignore"):
        u = _hash01(np.floor(x / PATCH_M).astype(np.int64), np.floor(y / PATCH_M).astype(np.int64))
    urban = geo.haversine_km(lon, lat, *VILNIUS) <= VILNIUS_RADIUS_KM
    cum_r, cum_u = np.cumsum(RURAL_P), np.cumsum(URBAN_P)
    k = np.where(urban, np.searchsorted(cum_u, u), np.searchsorted(cum_r, u))
    return np.asarray(CLASSES)[np.minimum(k, len(CLASSES) - 1)]


def summary(polygon_lonlat: BaseGeometry, n_samples: int = 1500) -> dict[str, float]:
    g = geo.geom_to_metric(polygon_lonlat)
    minx, miny, maxx, maxy = g.bounds
    step = max(np.sqrt((maxx - minx) * (maxy - miny) / n_samples), 50.0)
    gx, gy = np.meshgrid(
        np.arange(minx, maxx, step) + step / 2, np.arange(miny, maxy, step) + step / 2
    )
    gx, gy = gx.ravel(), gy.ravel()
    ok = shapely.contains_xy(g, gx, gy)
    if not ok.any():
        c = g.representative_point()
        gx, gy = np.array([c.x]), np.array([c.y])
    else:
        gx, gy = gx[ok], gy[ok]
    lon, lat = geo.lonlat(gx, gy)
    cls = class_at(lon, lat)
    shares = {c: round(float(np.mean(cls == c)), 4) for c in CLASSES}
    shares["other"] = round(max(0.0, 1.0 - sum(v for k, v in shares.items() if k != "other")), 4)
    return shares
