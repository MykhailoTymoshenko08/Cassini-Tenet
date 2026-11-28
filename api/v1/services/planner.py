"""Glue for /plan and /backtrack: target sector, routes, checkpoints, KPIs, hotspots.

The priority formula is real (docs/context.md §5.5); the inputs (land cover, roads) are
whatever the configured services return.
"""

from __future__ import annotations

import numpy as np
import shapely

from api.v1.errors import ApiError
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


def block_sum(m: np.ndarray, b: int) -> np.ndarray:
    pv, pu = (-m.shape[0]) % b, (-m.shape[1]) % b
    m = np.pad(m, ((0, pv), (0, pu)))
    return m.reshape(m.shape[0] // b, b, m.shape[1] // b, b).sum(axis=(1, 3))


def sectors(pr: Products, size_m: float = SECTOR_M):
    """~size_m square sectors: (x, y, mass) arrays, metric."""
    g = pr.grid
    b = max(1, round(size_m / g.cell_m))
    m = block_sum(g.mass, b)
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


def _assign(crews: list[Place], cargo_routes: list, cps: list, routing: RoutingService):
    """Fastest crew -> cargo; the others -> checkpoints in rank order.

    Rank 1 gets the remaining crew with the lowest ETA to it, then rank 2, and so on. With
    more crews than checkpoints, the extra crews double up starting again at rank 1.
    Returns [(crew, route, role, checkpoint_rank)] in request order.
    """
    best = min(range(len(crews)), key=lambda i: cargo_routes[i].eta_min)
    out = {best: (crews[best], cargo_routes[best], "to_cargo", None)}
    left = [i for i in range(len(crews)) if i != best]
    n = 0
    while left and cps:
        cp = cps[n % len(cps)]
        dest = RouteTarget(lon=cp.lon, lat=cp.lat, access_type="road")
        cand = {i: routing.route(crews[i], dest) for i in left}
        i = min(cand, key=lambda k: cand[k].eta_min)
        out[i] = (crews[i], cand[i], "to_checkpoint", cp.rank)
        left.remove(i)
        n += 1
    return [out[i] for i in sorted(out)]


def plan(
    pr: Products, level: float, crews: list[Place], origins: list[Place], k: int,
    routing: RoutingService, lc: LandCoverService,
) -> dict:  # fmt: skip
    t = select_target(pr, level, crews, lc)
    target = RouteTarget(lon=t["lon"], lat=t["lat"], access_type=t["access_type"])
    cargo_routes = [routing.route(c, target) for c in crews]
    coll = [routing.route(o, target, dispatch=False) for o in origins]
    collector_eta = round(min(r.eta_min for r in coll), 1)
    staffed_k = min(k, max(0, len(crews) - 1))
    cp = routing.checkpoints(pr.contours_ll[level], origins, staffed_k, density=sectors(pr))
    if len(crews) > 1 and not cp.checkpoints:
        raise ApiError(
            422,
            "checkpoints_unavailable",
            "No admissible checkpoint exists for the remaining crews",
        )
    assigned = _assign(crews, cargo_routes, cp.checkpoints, routing)
    road_access = next((r.access_type for r in cargo_routes if r.access_type), None)
    if road_access:  # the road network knows better than land cover
        t["access_type"] = road_access
    crew_eta = round(next(r.eta_min for _, r, role, _ in assigned if role == "to_cargo"), 1)

    route_feats = [
        {
            "type": "Feature", "id": i,
            "geometry": {"type": "LineString", "coordinates": [list(p) for p in r.coords]},
            "properties": {
                "crew_id": c.id, "eta_min": round(r.eta_min, 1), "dispatch_min": r.dispatch_min,
                "drive_min": r.drive_min, "walk_min": r.walk_min,
                "distance_km": round(r.distance_km, 2), "is_assigned": role == "to_cargo",
                "role": role, "checkpoint_rank": rank,
            },
        }
        for i, (c, r, role, rank) in enumerate(assigned)
    ]  # fmt: skip
    seg_feats = [
        {
            "type": "Feature", "id": n,
            "geometry": {"type": "LineString", "coordinates": [list(p) for p in coords]},
            "properties": {"crew_id": c.id, "mode": mode, "minutes": minutes},
        }
        for n, (c, mode, coords, minutes) in enumerate(
            (c, mode, coords, minutes)
            for c, r, _, _ in assigned
            for mode, coords, minutes in r.segments()
        )
    ]  # fmt: skip
    cp_feats = [
        {
            "type": "Feature", "id": c.rank,
            "geometry": {"type": "Point", "coordinates": geo.point_coords(c.lon, c.lat)},
            "properties": {
                "rank": c.rank, "covers_share": c.covers_share,
                "road_name": c.road_name, "road_class": c.road_class, "method": c.method,
                "ring_km": c.ring_km,
            },
        }
        for c in cp.checkpoints
    ]  # fmt: skip
    return {
        "_routing_mock": cp.source == "mock" or any(
            r.source == "mock" for r in [*cargo_routes, *coll, *(r for _, r, _, _ in assigned)]
        ),
        "_warnings": (["OSM computation used a request-local mock fallback"]
                      if routing.name == "osm" and (cp.source == "mock" or
                          any(r.source == "mock" for r in [*cargo_routes, *coll])) else []),
        "target": {
            "type": "Feature", "id": "target",
            "geometry": {"type": "Point", "coordinates": geo.point_coords(t["lon"], t["lat"])},
            "properties": {"p": t["p"], "access_type": t["access_type"]},
        },
        "routes": {"type": "FeatureCollection", "features": route_feats},
        "route_segments": {"type": "FeatureCollection", "features": seg_feats},
        "checkpoints": {"type": "FeatureCollection", "features": cp_feats},
        "collector_eta_min": collector_eta,
        "kpi": {
            "sealed": cp.sealed,
            "checkpoints_needed_to_seal": cp.checkpoints_needed_to_seal,
            "staffed_checkpoints": len(cp.checkpoints),
            "leak_share_strict": cp.leak_share,
            "crew_eta_min": crew_eta,
            "collector_eta_min": collector_eta,
            "margin_min": round(collector_eta - crew_eta, 1),
            "checkpoints_coverage": cp.coverage,
            "checkpoints_leak_share": cp.leak_share,
            "leak_share_fast": cp.leak_share_fast,
            "median_detour_added_min": cp.median_detour_added_min,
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
