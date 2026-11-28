"""pure functions: SimResult -> contours, tracks sample, launch shares, airport flags."""

from __future__ import annotations

from functools import lru_cache

import numpy as np
import shapely
from pyproj import Transformer
from rasterio import features
from rasterio.transform import Affine
from scipy.ndimage import gaussian_filter
from shapely.geometry import MultiPolygon, Polygon, shape
from shapely.ops import unary_union

from model import config as cfg
from model.simulate import LANDED_BY, LANDED_LT, LANDED_OTHER, SimResult

LEVELS = (0.5, 0.8, 0.95)
CELL_M = 500.0
SIGMA_CELLS = 4.0  # 2 km smoothing
PAD_M = 5000.0
SIMPLIFY_M = 100.0
MIN_PART_KM2 = 2.0  # drop specks around isolated landings


@lru_cache(maxsize=1)
def _fwd() -> Transformer:
    return Transformer.from_crs("EPSG:4326", cfg.AREA_CRS, always_xy=True)


@lru_cache(maxsize=1)
def _inv() -> Transformer:
    return Transformer.from_crs(cfg.AREA_CRS, "EPSG:4326", always_xy=True)


def to_metric(lon, lat) -> tuple[np.ndarray, np.ndarray]:
    x, y = _fwd().transform(np.asarray(lon, float), np.asarray(lat, float))
    return np.asarray(x), np.asarray(y)


def geom_to_lonlat(g):
    return shapely.transform(g, lambda c: np.column_stack(_inv().transform(c[:, 0], c[:, 1])))


def to_metric_geom(g):
    return shapely.transform(g, lambda c: np.column_stack(_fwd().transform(c[:, 0], c[:, 1])))


def _as_area(g) -> Polygon | MultiPolygon:
    if isinstance(g, (Polygon, MultiPolygon)):
        return g
    return MultiPolygon([p for p in getattr(g, "geoms", []) if isinstance(p, Polygon)])


def _drop_small(g: Polygon | MultiPolygon, min_km2: float = MIN_PART_KM2) -> Polygon | MultiPolygon:
    """remove polygon parts smaller than min_km2 (metric geometry); keep the largest if all small."""
    parts = list(getattr(g, "geoms", [g]))
    keep = [q for q in parts if q.area >= min_km2 * 1e6] or [max(parts, key=lambda q: q.area)]
    return keep[0] if len(keep) == 1 else MultiPolygon(keep)


def density_grid(x: np.ndarray, y: np.ndarray, w: np.ndarray | None = None):
    """500 m histogram over landing extent + 5 km pad, gaussian-smoothed, normalised to mass 1.
    returns (mass[ny, nx], affine transform with row 0 = north)."""
    x0 = np.floor((x.min() - PAD_M) / CELL_M) * CELL_M
    y0 = np.floor((y.min() - PAD_M) / CELL_M) * CELL_M
    x1 = np.ceil((x.max() + PAD_M) / CELL_M) * CELL_M
    y1 = np.ceil((y.max() + PAD_M) / CELL_M) * CELL_M
    nx, ny = int(round((x1 - x0) / CELL_M)), int(round((y1 - y0) / CELL_M))
    h, _, _ = np.histogram2d(y, x, bins=[ny, nx], range=[[y0, y1], [x0, x1]], weights=w)
    m = gaussian_filter(h, SIGMA_CELLS, mode="constant")
    m = m[::-1]  # north-up for rasterio
    m /= m.sum()
    return m, Affine(CELL_M, 0, x0, 0, -CELL_M, y1)


def mass_thresholds(mass: np.ndarray, levels=LEVELS) -> dict[float, float]:
    """density threshold whose superlevel set holds each mass level."""
    flat = np.sort(mass.ravel())[::-1]
    cum = np.cumsum(flat)
    return {lv: float(flat[min(int(np.searchsorted(cum, lv)), flat.size - 1)]) for lv in levels}


def contours_metric(sim: SimResult, levels=LEVELS) -> dict[float, Polygon | MultiPolygon]:
    """nested hpd regions of landing points in cfg.AREA_CRS; holes kept.
    prior: all particles landed in lt (conditioned); posterior: every landed particle."""
    landed = sim.status <= LANDED_OTHER
    return contours_points_metric(sim.end_lon[landed], sim.end_lat[landed], None, levels)


def contours_points_metric(lon, lat, w=None, levels=LEVELS) -> dict[float, Polygon | MultiPolygon]:
    """nested hpd regions of (weighted) lon/lat points in cfg.AREA_CRS; holes kept."""
    x, y = to_metric(lon, lat)
    mass, tf = density_grid(x, y, w)
    thr = mass_thresholds(mass, levels)
    out, prev = {}, None
    for lv in sorted(levels):
        mask = (mass >= thr[lv]).astype(np.uint8)
        polys = [shape(g) for g, _ in features.shapes(mask, mask=mask.astype(bool), transform=tf)]
        g = unary_union(polys).simplify(SIMPLIFY_M, preserve_topology=True)
        if not g.is_valid:
            g = g.buffer(0)
        g = _drop_small(_as_area(g))
        if prev is not None:  # simplification can nibble the outer edge; keep levels nested
            g = g.union(prev)
        out[lv] = prev = _as_area(g)
    return out


HOTSPOT_KM2 = 30.0
PLAN_MAX_KM2 = 40.0  # /plan min-cut works on zones up to this size (routing.checkpoints.min_cut_max_area_km2)


def hotspot_points_metric(lon, lat, w=None, target_km2: float = HOTSPOT_KM2) -> tuple[Polygon | MultiPolygon, float]:
    """densest cells adding up to ~target_km2 (same grid as the contours); returns (geometry, mass)."""
    x, y = to_metric(lon, lat)
    mass, tf = density_grid(x, y, w)
    n = max(1, int(round(target_km2 * 1e6 / CELL_M**2)))
    order = np.argsort(mass.ravel())[::-1][:n]
    mask = np.zeros(mass.size, np.uint8)
    mask[order] = 1
    mask = mask.reshape(mass.shape)
    polys = [shape(g) for g, _ in features.shapes(mask, mask=mask.astype(bool), transform=tf)]
    g = unary_union(polys).simplify(SIMPLIFY_M, preserve_topology=True)
    g = _drop_small(_as_area(g if g.is_valid else g.buffer(0)))
    return _as_area(g), float(mass.ravel()[order].sum())


def plan_zone(sim: SimResult, contours_m: dict) -> dict:
    """zone for /plan min-cut: zone80 if <= 40 km², else the 50% core if <= 40 km², else the
    ~30 km² top-density hotspot. geometry in lon/lat."""
    for lv, rule in ((0.8, "zone80"), (0.5, "core50")):
        a = area_km2(contours_m[lv])
        if a <= PLAN_MAX_KM2:
            return {"rule": rule, "level": lv, "mass": lv, "area_km2": round(a, 2),
                    "geometry": _as_area(geom_to_lonlat(contours_m[lv]))}
    landed = sim.status <= LANDED_OTHER
    g, m = hotspot_points_metric(sim.end_lon[landed], sim.end_lat[landed])
    return {"rule": "hotspot", "level": None, "mass": round(m, 4), "area_km2": round(area_km2(g), 2),
            "geometry": _as_area(geom_to_lonlat(g))}


def contours_lonlat(sim: SimResult, levels=LEVELS) -> dict[float, Polygon | MultiPolygon]:
    return {lv: _as_area(geom_to_lonlat(g)) for lv, g in contours_metric(sim, levels).items()}


def area_km2(g_metric) -> float:
    return float(g_metric.area) / 1e6


def crossed_airport(sim: SimResult) -> np.ndarray:
    """bool per particle: track came within AIRPORT_BUFFER_KM of the airport."""
    return sim.min_airport_km <= cfg.AIRPORT_BUFFER_KM


def tracks_sample(sim: SimResult, k: int = 40, step_s: int = 300, seed: int = 0) -> list[dict]:
    """k landed tracks, one point per step_s from launch to landing, coords rounded to 5 dp."""
    lt = np.flatnonzero(sim.status <= LANDED_OTHER)
    if lt.size == 0 or sim.tracks.shape[1] == 0:
        return []
    pick = np.sort(np.random.default_rng(seed).choice(lt, size=min(k, lt.size), replace=False))
    every = max(1, int(round(step_s / sim.params.get("track_dt_s", sim.params["dt_s"]))))
    out = []
    for i in pick:
        k0 = int(np.searchsorted(sim.times, sim.launch_time[i]))
        k1 = int(np.searchsorted(sim.times, sim.end_time[i]))
        ks = np.unique(np.r_[np.arange(k0, k1, every), min(k1, sim.times.size - 1)])
        tr = sim.tracks[i, ks]
        ok = ~np.isnan(tr[:, 0])
        out.append({
            "id": int(i),
            "coordinates": np.round(tr[ok, :2].astype(float), 5).tolist(),
            "times": [int(t) for t in sim.times[ks][ok]],
        })
    return out


def launch_shares(sim: SimResult) -> dict[str, float]:
    """landing shares over ALL launched particles (before lt conditioning)."""
    st = sim.meta["all_status"]
    n = max(st.size, 1)
    lt = float((st == LANDED_LT).sum()) / n
    by = float((st == LANDED_BY).sum()) / n
    return {
        "share_in_lithuania_launched": round(lt, 4),
        "share_back_to_belarus": round(by, 4),
        "share_outside_lithuania": round(max(0.0, 1.0 - lt - by), 4),  # lv, ru, left region, oot
        "viability": round(float(sim.meta["viability"]), 4),
    }


def launch_centroid(sim: SimResult) -> list[float]:
    lt = sim.status == LANDED_LT
    return [round(float(np.mean(sim.launch_lon[lt])), 5), round(float(np.mean(sim.launch_lat[lt])), 5)]
