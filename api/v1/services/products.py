"""SimulationResult -> API layers (particles, contours, heatmap, stats).

Works from particles, from ready-made contours, or both:
- particles only: contours are HPD regions of a KDE over the particles;
- contours only: pseudo-particles are sampled from the contour shells for heatmap/stats;
- both: model contours are used as-is, particles feed heatmap/stats.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import shapely
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry

from api.v1.mocks.borders import in_belarus, in_lithuania
from api.v1.services import geo
from api.v1.services.density import DensityGrid, contours_metric, density_grid, heatmap_cells
from api.v1.services.model_adapter import ParticleSet, SimulationResult
from core.config import load_params

MAX_PARTICLES_OUT = 2000
MAX_KDE_POINTS = 5000


def contour_levels() -> list[float]:
    return [float(v) for v in load_params()["zone"]["contours"]]


@dataclass
class Products:
    particles: ParticleSet
    pseudo_particles: bool  # True when sampled from model contours
    grid: DensityGrid
    contours_xy: dict[float, Polygon | MultiPolygon]  # metric
    contours_ll: dict[float, Polygon | MultiPolygon]  # lon/lat

    def area_km2(self, level: float) -> float:
        return geo.area_km2(self.contours_xy[level])


def _sample_in(g_xy: BaseGeometry, n: int, r: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    if n <= 0 or g_xy.is_empty:
        return np.empty(0), np.empty(0)
    minx, miny, maxx, maxy = g_xy.bounds
    xs, ys = [], []
    while sum(map(len, xs)) < n:
        x = r.uniform(minx, maxx, 4 * n)
        y = r.uniform(miny, maxy, 4 * n)
        ok = shapely.contains_xy(g_xy, x, y)
        xs.append(x[ok])
        ys.append(y[ok])
    return np.concatenate(xs)[:n], np.concatenate(ys)[:n]


def particles_from_contours(contours_xy: dict, n: int, seed: int) -> ParticleSet:
    """Pseudo-particles: mass of each contour shell spread uniformly inside it."""
    r = np.random.default_rng(seed)
    levels = sorted(contours_xy)
    prev, prev_level, xs, ys = None, 0.0, [], []
    for lv in levels:
        g = contours_xy[lv]
        shell = g if prev is None else g.difference(prev)
        x, y = _sample_in(shell, round(n * (lv - prev_level)), r)
        xs.append(x)
        ys.append(y)
        prev, prev_level = g, lv
    rest = round(n * (1 - prev_level))  # remaining mass: 3 km ring outside the top level
    x, y = _sample_in(prev.buffer(3000).difference(prev), rest, r)
    xs.append(x)
    ys.append(y)
    lon, lat = geo.lonlat(np.concatenate(xs), np.concatenate(ys))
    return ParticleSet(lon=lon, lat=lat)


def build_products(result: SimulationResult) -> Products:
    levels = contour_levels()
    if result.contours:
        cxy = {float(k): geo.geom_to_metric(v) for k, v in result.contours.items()}
    else:
        cxy = None
    if result.particles is not None:
        ps, pseudo = result.particles, False
    else:
        ps, pseudo = particles_from_contours(cxy, 4000, result.seed), True

    x, y = geo.xy(ps.lon, ps.lat)
    w = ps.weight
    if len(ps) > MAX_KDE_POINTS:
        idx = np.random.default_rng(result.seed).choice(len(ps), MAX_KDE_POINTS, replace=False)
        x, y, w = x[idx], y[idx], w[idx]
    grid = density_grid(x, y, w)
    if cxy is None:
        cxy = contours_metric(grid, levels)
    cll = {k: geo.geom_to_lonlat(v) for k, v in cxy.items()}
    return Products(ps, pseudo, grid, cxy, cll)


# --- response pieces (plain dicts, validated by the response_model) ----------------


def _iso(a: np.ndarray | None, i: int) -> str | None:
    return None if a is None else np.datetime_as_string(a[i], unit="s") + "Z"


def _subsample(n: int, seed: int) -> np.ndarray:
    if n <= MAX_PARTICLES_OUT:
        return np.arange(n)
    return np.sort(np.random.default_rng(seed).choice(n, MAX_PARTICLES_OUT, replace=False))


def particles_fc(ps: ParticleSet, seed: int) -> dict:
    idx = _subsample(len(ps), seed)
    w = ps.weight[idx] / ps.weight[idx].sum()
    dur = ps.flight_duration_min
    feats = [
        {
            "type": "Feature",
            "id": int(i),
            "geometry": {"type": "Point", "coordinates": geo.point_coords(ps.lon[i], ps.lat[i])},
            "properties": {
                "id": int(i),
                "weight": round(float(wi), 8),
                "landed_at": _iso(ps.landed_at, i),
                "flight_duration_min": None if dur is None else round(float(dur[i]), 1),
            },
        }
        for i, wi in zip(idx.tolist(), w)
    ]
    return {"type": "FeatureCollection", "features": feats}


def launch_points_fc(ps: ParticleSet, seed: int) -> dict:
    idx = _subsample(len(ps), seed)
    w = ps.weight[idx] / ps.weight[idx].sum()
    dur = ps.flight_duration_min
    feats = [
        {
            "type": "Feature",
            "id": int(i),
            "geometry": {"type": "Point", "coordinates": geo.point_coords(ps.lon[i], ps.lat[i])},
            "properties": {
                "id": int(i),
                "weight": round(float(wi), 8),
                "launched_at": _iso(ps.launched_at, i),
                "flight_duration_min": None if dur is None else round(float(dur[i]), 1),
            },
        }
        for i, wi in zip(idx.tolist(), w)
    ]
    return {"type": "FeatureCollection", "features": feats}


def contours_fc(pr: Products) -> dict:
    feats = [
        {
            "type": "Feature",
            "id": round(lv * 100),
            "geometry": geo.area_geojson(pr.contours_ll[lv]),
            "properties": {"level": lv, "area_km2": round(pr.area_km2(lv), 2)},
        }
        for lv in sorted(pr.contours_ll)
    ]
    return {"type": "FeatureCollection", "features": feats}


def heatmap_fc(pr: Products) -> dict:
    x, y, inten = heatmap_cells(pr.grid)
    lon, lat = geo.lonlat(x, y)
    feats = [
        {
            "type": "Feature",
            "id": i,
            "geometry": {"type": "Point", "coordinates": geo.point_coords(lo, la)},
            "properties": {"intensity": round(float(v), 4)},
        }
        for i, (lo, la, v) in enumerate(zip(lon, lat, inten))
    ]
    return {"type": "FeatureCollection", "features": feats}


# real/cached adapters put shares over ALL launched balloons in result.params (their particles
# are LT-conditioned, so shares from particles would be ~1 / 0 / 0)
_PARAM_SHARES = {
    "share_in_lithuania": "share_in_lithuania_launched",
    "share_back_to_belarus": "share_back_to_belarus",
    "share_outside_lithuania": "share_outside_lithuania",
}


def stats(pr: Products, params: dict | None = None) -> dict:
    ps = pr.particles
    ap = load_params()["airport"]
    if ps.crossed_airport is not None:
        risk = float(ps.weight @ ps.crossed_airport.astype(float))
    else:  # TODO(real): needs trajectories; landings inside the buffer as a lower bound
        d = geo.haversine_km(ps.lon, ps.lat, ap["lon"], ap["lat"])
        risk = float(ps.weight @ (d <= ap["buffer_km"]).astype(float))
    params = params or {}
    if all(k in params for k in _PARAM_SHARES.values()):
        lt, by, other = (round(float(params[k]), 4) for k in _PARAM_SHARES.values())
    else:
        lt_mask = in_lithuania(ps.lon, ps.lat)
        by_mask = in_belarus(ps.lon, ps.lat) & ~lt_mask
        lt = round(float(ps.weight @ lt_mask.astype(float)), 4)
        by = round(float(ps.weight @ by_mask.astype(float)), 4)
        other = round(max(0.0, 1.0 - lt - by), 4)  # LV, PL, RU, ...: the three shares sum to 1
    return {
        "zone80_area_km2": round(pr.area_km2(0.8), 2),
        "airport_risk": {"probability": round(risk, 4), "buffer_km": float(ap["buffer_km"])},
        "share_in_lithuania": lt,
        "share_back_to_belarus": by,
        "share_outside_lithuania": other,
    }


def mass_in(pr: Products, g_xy: BaseGeometry) -> float:
    x, y = geo.xy(pr.particles.lon, pr.particles.lat)
    return float(pr.particles.weight @ shapely.contains_xy(g_xy, x, y).astype(float))


def simulation_body(simulation_id: str, result: SimulationResult, pr: Products, lc) -> dict:
    """Fields shared by /simulate and /assimilate responses (meta added by the router)."""
    return {
        "simulation_id": simulation_id,
        "night": result.night.isoformat(),
        "seed": result.seed,
        "n_particles": result.n_particles,
        "particles": particles_fc(pr.particles, result.seed),
        "contours": contours_fc(pr),
        "heatmap": heatmap_fc(pr),
        "stats": stats(pr, result.params),
        "landcover_summary": lc.summary(pr.contours_ll[0.8]),
    }
