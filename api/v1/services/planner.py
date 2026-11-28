"""Glue for /plan and /backtrack: target sector, routes, checkpoints, KPIs, hotspots.

The priority formula is real (docs/context.md §5.5); the inputs (land cover, roads) are
whatever the configured services return.
"""

from __future__ import annotations

import numpy as np
import shapely

from api.v1.services import geo
from api.v1.services.landcover import LandCoverService
from api.v1.services.products import Products
from api.v1.services.routing import Place, RouteTarget, RoutingService
from core.config import load_params

SECTOR_M = 1000.0
ACCESS_TYPE = {
    "agricultural": "road", "urban": "road", "forest": "track",
    "wetland": "offroad", "water": "offroad", "other": "offroad",
}  # fmt: skip
CREW_SPEED_SCALE_KM = 50.0  # priority halves at this straight-line distance to the nearest crew


def _block_sum(m: np.ndarray, b: int) -> np.ndarray:
    pv, pu = (-m.shape[0]) % b, (-m.shape[1]) % b
    m = np.pad(m, ((0, pv), (0, pu)))
    return m.reshape(m.shape[0] // b, b, m.shape[1] // b, b).sum(axis=(1, 3))


def sectors(pr: Products, size_m: float = SECTOR_M):
    """~size_m square sectors: (x, y, mass) arrays, metric."""
    g = pr.grid
    b = max(1, round(size_m / g.cell_m))
    m = _block_sum(g.mass, b)
    iv, iu = np.nonzero(m > 0)
    cell = g.cell_m * b
    x, y = g.uv_to_xy(g.u0 + (iu + 0.5) * cell, g.v0 + (iv + 0.5) * cell)
    return x, y, m[iv, iu]


def select_target(pr: Products, level: float, crews: list[Place], lc: LandCoverService) -> dict:
    x, y, mass = sectors(pr)
    inside = shapely.contains_xy(pr.contours_xy[level], x, y)
    if inside.any():
        x, y, mass = x[inside], y[inside], mass[inside]
    lon, lat = geo.lonlat(x, y)
    cls = lc.class_at(lon, lat)
    acc_cfg = load_params()["search_priority"]["landcover_access"]
    acc_map = {**acc_cfg, "agricultural": acc_cfg["field"], "other": 0.5}
    access = np.array([acc_map.get(c, 0.5) for c in cls])
    cx, cy = geo.xy([c.lon for c in crews], [c.lat for c in crews])
    d_km = np.min(np.hypot(x[:, None] - cx[None, :], y[:, None] - cy[None, :]), axis=1) / 1000
    priority = mass * access / (1 + d_km / CREW_SPEED_SCALE_KM)
    i = int(np.argmax(priority))
    return {
        "lon": float(lon[i]), "lat": float(lat[i]), "p": round(float(mass[i]), 4),
        "access_type": ACCESS_TYPE.get(str(cls[i]), "offroad"),
    }  # fmt: skip


def plan(
    pr: Products, level: float, crews: list[Place], origins: list[Place], k: int,
    routing: RoutingService, lc: LandCoverService,
) -> dict:  # fmt: skip
    t = select_target(pr, level, crews, lc)
    target = RouteTarget(lon=t["lon"], lat=t["lat"], access_type=t["access_type"])
    routes = [(c, routing.route(c, target)) for c in crews]
    best = min(range(len(routes)), key=lambda i: routes[i][1].eta_min)
    coll = [routing.route(o, target, dispatch=False) for o in origins]
    collector_eta = round(min(r.eta_min for r in coll), 1)
    cp = routing.checkpoints(pr.contours_ll[level], origins, k)
    crew_eta = round(routes[best][1].eta_min, 1)

    route_feats = [
        {
            "type": "Feature", "id": i,
            "geometry": {"type": "LineString", "coordinates": [list(p) for p in r.coords]},
            "properties": {
                "crew_id": c.id, "eta_min": round(r.eta_min, 1), "dispatch_min": r.dispatch_min,
                "drive_min": r.drive_min, "walk_min": r.walk_min,
                "distance_km": round(r.distance_km, 2), "is_assigned": i == best,
            },
        }
        for i, (c, r) in enumerate(routes)
    ]  # fmt: skip
    cp_feats = [
        {
            "type": "Feature", "id": c.rank,
            "geometry": {"type": "Point", "coordinates": geo.point_coords(c.lon, c.lat)},
            "properties": {
                "rank": c.rank, "covers_share": c.covers_share,
                "road_name": c.road_name, "road_class": c.road_class,
            },
        }
        for c in cp.checkpoints
    ]  # fmt: skip
    return {
        "target": {
            "type": "Feature", "id": "target",
            "geometry": {"type": "Point", "coordinates": geo.point_coords(t["lon"], t["lat"])},
            "properties": {"p": t["p"], "access_type": t["access_type"]},
        },
        "routes": {"type": "FeatureCollection", "features": route_feats},
        "checkpoints": {"type": "FeatureCollection", "features": cp_feats},
        "collector_eta_min": collector_eta,
        "kpi": {
            "crew_eta_min": crew_eta,
            "collector_eta_min": collector_eta,
            "margin_min": round(collector_eta - crew_eta, 1),
            "checkpoints_coverage": cp.coverage,
        },
    }  # fmt: skip


def hotspots(pr: Products, n: int = 3, radius_km: float = 8.0, min_sep_km: float = 15.0) -> list:
    """Top launch areas: peaks of 2 km sector mass, non-max suppressed, share within radius."""
    x, y, mass = sectors(pr, 2000.0)
    px, py = geo.xy(pr.particles.lon, pr.particles.lat)
    w = pr.particles.weight
    picked: list[tuple[float, float]] = []
    for i in np.argsort(mass)[::-1]:
        if all(np.hypot(x[i] - a, y[i] - b) >= min_sep_km * 1000 for a, b in picked):
            picked.append((float(x[i]), float(y[i])))
        if len(picked) == n:
            break
    out = []
    for rank, (a, b) in enumerate(picked, start=1):
        share = float(w @ (np.hypot(px - a, py - b) <= radius_km * 1000).astype(float))
        lon, lat = geo.lonlat(a, b)
        out.append({
            "rank": rank, "lat": round(float(lat), 5), "lon": round(float(lon), 5),
            "share": round(share, 4), "radius_km": radius_km,
        })  # fmt: skip
    return out
