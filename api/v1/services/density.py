"""Weighted points -> density grid -> nested HPD contours and heatmap points.

Real logic, not a mock: the real adapter reuses it when the model returns particles.
The KDE is a full-covariance Gaussian (Scott bandwidth), computed as a histogram in the
cloud's principal axes plus a separable Gaussian filter.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from affine import Affine
from rasterio import features
from scipy.ndimage import gaussian_filter
from shapely import affinity
from shapely.geometry import MultiPolygon, Polygon, shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

MAX_CELLS_PER_AXIS = 260
MIN_CELL_M = 40.0
MAX_CELL_M = 500.0
MIN_BANDWIDTH_M = 150.0


@dataclass
class DensityGrid:
    """mass[iv, iu]: probability mass per cell in the rotated (u, v) frame; sums to 1."""

    mu: np.ndarray  # (2,) metric mean
    R: np.ndarray  # (2, 2) columns = principal axes; xy = mu + R @ uv
    u0: float
    v0: float
    cell_m: float
    mass: np.ndarray

    def uv_to_xy(self, u, v) -> tuple[np.ndarray, np.ndarray]:
        x = self.mu[0] + self.R[0, 0] * u + self.R[0, 1] * v
        y = self.mu[1] + self.R[1, 0] * u + self.R[1, 1] * v
        return x, y

    def xy_to_uv(self, x, y) -> tuple[np.ndarray, np.ndarray]:
        dx, dy = np.asarray(x) - self.mu[0], np.asarray(y) - self.mu[1]
        return self.R[0, 0] * dx + self.R[1, 0] * dy, self.R[0, 1] * dx + self.R[1, 1] * dy

    def geom_uv_to_xy(self, g: BaseGeometry) -> BaseGeometry:
        R, mu = self.R, self.mu
        return affinity.affine_transform(g, [R[0, 0], R[0, 1], R[1, 0], R[1, 1], mu[0], mu[1]])

    def cell_centers_xy(self) -> tuple[np.ndarray, np.ndarray]:
        nv, nu = self.mass.shape
        u = self.u0 + (np.arange(nu) + 0.5) * self.cell_m
        v = self.v0 + (np.arange(nv) + 0.5) * self.cell_m
        uu, vv = np.meshgrid(u, v)
        return self.uv_to_xy(uu, vv)


def density_grid(x: np.ndarray, y: np.ndarray, w: np.ndarray | None = None) -> DensityGrid:
    x, y = np.asarray(x, float), np.asarray(y, float)
    w = np.full(x.size, 1.0 / x.size) if w is None else np.asarray(w, float) / np.sum(w)
    pts = np.stack([x, y], axis=1)
    mu = w @ pts
    d = pts - mu
    cov = (d * w[:, None]).T @ d
    evals, R = np.linalg.eigh(cov)
    if np.linalg.det(R) < 0:  # keep a proper rotation
        R[:, 1] *= -1
    uv = d @ R
    n_eff = 1.0 / np.sum(w**2)
    h = np.maximum(np.sqrt(np.maximum(evals, 0)) * n_eff ** (-1 / 6), MIN_BANDWIDTH_M)
    lo = uv.min(axis=0) - 4 * h
    hi = uv.max(axis=0) + 4 * h
    span = float(np.max(hi - lo))
    cell = float(np.clip(max(span / MAX_CELLS_PER_AXIS, h.min() / 3), MIN_CELL_M, MAX_CELL_M))
    nu, nv = (np.ceil((hi - lo) / cell).astype(int) + 1).tolist()
    H, _, _ = np.histogram2d(
        uv[:, 1], uv[:, 0], bins=[nv, nu],
        range=[[lo[1], lo[1] + nv * cell], [lo[0], lo[0] + nu * cell]], weights=w,
    )  # fmt: skip
    D = gaussian_filter(H, sigma=(h[1] / cell, h[0] / cell), mode="constant", truncate=4.0)
    D = np.clip(D, 0, None)
    D /= max(D.sum(), 1e-300)
    return DensityGrid(mu=mu, R=R, u0=float(lo[0]), v0=float(lo[1]), cell_m=cell, mass=D)


def hpd_thresholds(mass: np.ndarray, levels: list[float]) -> dict[float, float]:
    flat = np.sort(mass.ravel())[::-1]
    cum = np.cumsum(flat)
    return {lv: float(flat[min(int(np.searchsorted(cum, lv)), flat.size - 1)]) for lv in levels}


def _as_area(g: BaseGeometry) -> Polygon | MultiPolygon:
    if isinstance(g, (Polygon, MultiPolygon)):
        return g
    polys = [p for p in getattr(g, "geoms", []) if isinstance(p, Polygon)]
    return MultiPolygon(polys)


def contours_metric(grid: DensityGrid, levels: list[float]) -> dict[float, Polygon | MultiPolygon]:
    """Nested HPD regions (metric CRS). Level 0.5 inside 0.8 inside 0.95."""
    thr = hpd_thresholds(grid.mass, levels)
    tf = Affine(grid.cell_m, 0, grid.u0, 0, grid.cell_m, grid.v0)
    smooth = grid.cell_m * 0.6
    out = {}
    for lv in sorted(levels):
        mask = (grid.mass >= thr[lv]).astype(np.uint8)
        polys = [shape(g) for g, val in features.shapes(mask, mask=mask.astype(bool), transform=tf)]
        g_uv = unary_union(polys).buffer(smooth, quad_segs=4).buffer(-smooth, quad_segs=4)
        g_uv = g_uv.simplify(grid.cell_m * 0.25, preserve_topology=True)
        out[lv] = _as_area(grid.geom_uv_to_xy(g_uv))
    return out


def heatmap_cells(grid: DensityGrid, max_points: int = 800, min_intensity: float = 0.02):
    """Coarsened density for a heatmap layer: (x, y, intensity 0..1) arrays."""
    nv, nu = grid.mass.shape
    b = max(1, int(np.ceil(max(nu, nv) / 80)))
    pv, pu = (-nv) % b, (-nu) % b
    m = np.pad(grid.mass, ((0, pv), (0, pu)))
    m = m.reshape(m.shape[0] // b, b, m.shape[1] // b, b).sum(axis=(1, 3))
    inten = m / max(m.max(), 1e-300)
    iv, iu = np.nonzero(inten >= min_intensity)
    vals = inten[iv, iu]
    order = np.argsort(vals)[::-1][:max_points]
    iv, iu, vals = iv[order], iu[order], vals[order]
    cell = grid.cell_m * b
    u = grid.u0 + (iu + 0.5) * cell
    v = grid.v0 + (iv + 0.5) * cell
    x, y = grid.uv_to_xy(u, v)
    return x, y, vals
