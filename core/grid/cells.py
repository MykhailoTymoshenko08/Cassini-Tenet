"""Square metric grid over the AOI and sparse GeoJSON export."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from pyproj import Transformer

from core.config import load_params


@lru_cache(maxsize=4)
def _tf(src: str, dst: str) -> Transformer:
    return Transformer.from_crs(src, dst, always_xy=True)


def to_metric(lon, lat):
    c = load_params()["crs"]
    return _tf(c["export"], c["metric"]).transform(lon, lat)


def to_lonlat(x, y):
    c = load_params()["crs"]
    return _tf(c["metric"], c["export"]).transform(x, y)


@dataclass(frozen=True)
class Grid:
    x0: float  # metric origin (lower-left corner)
    y0: float
    cell_m: float
    nx: int
    ny: int

    def centers(self) -> tuple[np.ndarray, np.ndarray]:
        """Cell-center metric coordinates, shape (ny, nx)."""
        xs = self.x0 + (np.arange(self.nx) + 0.5) * self.cell_m
        ys = self.y0 + (np.arange(self.ny) + 0.5) * self.cell_m
        return np.meshgrid(xs, ys)

    def centers_lonlat(self) -> tuple[np.ndarray, np.ndarray]:
        x, y = self.centers()
        return to_lonlat(x, y)


def make_grid(cell_m: float, bbox: dict | None = None) -> Grid:
    """Grid covering `bbox` (lon/lat dict, default AOI) in the metric CRS."""
    b = bbox or load_params()["aoi"]
    lon = np.array([b["lon_min"], b["lon_max"], b["lon_min"], b["lon_max"]])
    lat = np.array([b["lat_min"], b["lat_min"], b["lat_max"], b["lat_max"]])
    x, y = to_metric(lon, lat)
    x0, y0 = float(np.min(x)), float(np.min(y))
    nx = int(np.ceil((np.max(x) - x0) / cell_m))
    ny = int(np.ceil((np.max(y) - y0) / cell_m))
    return Grid(x0, y0, cell_m, nx, ny)


def top_mass_cells(p: np.ndarray, mass: float = 0.99, max_cells: int = 5000) -> np.ndarray:
    """Flat indices of the highest cells holding `mass` of the total, capped at `max_cells`."""
    flat = p.ravel()
    order = np.argsort(flat)[::-1]
    cum = np.cumsum(flat[order])
    total = cum[-1] if cum.size and cum[-1] > 0 else 1.0
    n = int(np.searchsorted(cum, mass * total) + 1)
    order = order[: min(n, max_cells)]
    return order[flat[order] > 0]


def cell_polygons(grid: Grid, flat_idx: np.ndarray) -> list[list[list[tuple[float, float]]]]:
    """GeoJSON polygon rings (lon/lat) for the given flat cell indices."""
    iy, ix = np.divmod(flat_idx, grid.nx)
    x = grid.x0 + ix * grid.cell_m
    y = grid.y0 + iy * grid.cell_m
    d = grid.cell_m
    cx = np.stack([x, x + d, x + d, x, x], axis=1)
    cy = np.stack([y, y, y + d, y + d, y], axis=1)
    lon, lat = to_lonlat(cx, cy)
    lon, lat = np.round(lon, 5), np.round(lat, 5)
    return [[list(zip(lo.tolist(), la.tolist()))] for lo, la in zip(lon, lat)]
