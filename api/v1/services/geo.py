"""Geometry helpers: metric <-> lon/lat, GeoJSON export, areas.

Metric work uses LKS-94 (EPSG:3346) from config.crs.metric; GeoJSON is EPSG:4326.
"""

from __future__ import annotations

import numpy as np
import shapely
from shapely.geometry import MultiPolygon, Polygon, mapping
from shapely.geometry.base import BaseGeometry
from shapely.geometry.polygon import orient

from core.grid.cells import to_lonlat, to_metric

COORD_DECIMALS = 5  # ~1 m


def xy(lon, lat) -> tuple[np.ndarray, np.ndarray]:
    x, y = to_metric(np.asarray(lon, float), np.asarray(lat, float))
    return np.asarray(x), np.asarray(y)


def lonlat(x, y) -> tuple[np.ndarray, np.ndarray]:
    lo, la = to_lonlat(np.asarray(x, float), np.asarray(y, float))
    return np.asarray(lo), np.asarray(la)


def _apply(fn):
    def f(coords: np.ndarray) -> np.ndarray:
        a, b = fn(coords[:, 0], coords[:, 1])
        return np.column_stack([a, b])

    return f


def geom_to_metric(g: BaseGeometry) -> BaseGeometry:
    return shapely.transform(g, _apply(to_metric))


def geom_to_lonlat(g: BaseGeometry) -> BaseGeometry:
    return shapely.transform(g, _apply(to_lonlat))


def area_km2(g_metric: BaseGeometry) -> float:
    return float(g_metric.area / 1e6)


def _round(obj):
    if isinstance(obj, (list, tuple)):
        if obj and isinstance(obj[0], (int, float)):
            return [round(float(v), COORD_DECIMALS) for v in obj]
        return [_round(o) for o in obj]
    return obj


def area_geojson(g_lonlat: BaseGeometry) -> dict:
    """Polygon/MultiPolygon as RFC 7946 GeoJSON: exterior rings counter-clockwise, rounded."""
    if isinstance(g_lonlat, Polygon):
        g = orient(g_lonlat, 1.0)
    elif isinstance(g_lonlat, MultiPolygon):
        g = MultiPolygon([orient(p, 1.0) for p in g_lonlat.geoms])
    else:
        raise TypeError(f"expected Polygon/MultiPolygon, got {g_lonlat.geom_type}")
    m = mapping(g)
    return {"type": m["type"], "coordinates": _round(m["coordinates"])}


def point_coords(lon: float, lat: float) -> list[float]:
    return [round(float(lon), COORD_DECIMALS), round(float(lat), COORD_DECIMALS)]


def haversine_km(lon1, lat1, lon2, lat2):
    lon1, lat1, lon2, lat2 = map(np.radians, (lon1, lat1, lon2, lat2))
    a = (
        np.sin((lat2 - lat1) / 2) ** 2
        + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    )
    return 6371.0 * 2 * np.arcsin(np.sqrt(a))


def dist_point_segment(px, py, ax, ay, bx, by):
    """Distance from point (px, py) to segments a-b (vectorised over a, b). Metric units."""
    dx, dy = bx - ax, by - ay
    L2 = np.maximum(dx * dx + dy * dy, 1e-9)
    t = np.clip(((px - ax) * dx + (py - ay) * dy) / L2, 0, 1)
    return np.hypot(ax + t * dx - px, ay + t * dy - py)
