"""Fake routes and checkpoints that look plausible on a map. No road graph.

Routes: polyline with smooth lateral wiggle (roads are never straight), speed by trip length,
optional slow track leg or walk leg at the end.
Checkpoints: collector routes approach the zone from each origin's direction (+-20 deg
spread); candidate entry points every 10 deg on a ring 1.5 km outside the zone; greedy
max coverage.

TODO(real): replace with OSM shortest paths and min node cut (api/v1/services/routing.py).
"""

from __future__ import annotations

import numpy as np
from shapely.geometry import LineString, MultiPoint
from shapely.geometry import Point as SPoint
from shapely.geometry.base import BaseGeometry

from api.v1.mocks.trajectories import rng_for
from api.v1.services import geo
from api.v1.services.routing import Checkpoint, CheckpointPlan, Place, Route, RouteTarget
from core.config import load_params

RING_OFFSET_M = 1500.0
CANDIDATE_STEP_DEG = 10
COVER_HALF_ANGLE_DEG = 12
ROUTES_PER_ORIGIN = 60
APPROACH_SPREAD_DEG = 20


def _polyline(sx, sy, tx, ty, r: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    dx, dy = tx - sx, ty - sy
    s = float(np.hypot(dx, dy))
    if s < 1:
        return np.array([sx, tx]), np.array([sy, ty])
    k = int(np.clip(s / 2500, 3, 14))
    t = np.linspace(0, 1, k + 2)
    ph = r.uniform(0, 2 * np.pi, 2)
    amp = 0.07 * s * r.uniform(0.6, 1.0)
    off = (
        amp
        * np.sin(np.pi * t)
        * (0.7 * np.sin(2 * np.pi * t + ph[0]) + 0.3 * np.sin(5 * t + ph[1]))
    )
    nx, ny = -dy / s, dx / s
    return sx + t * dx + off * nx, sy + t * dy + off * ny


def _length_km(x, y) -> float:
    return float(np.sum(np.hypot(np.diff(x), np.diff(y))) / 1000)


def mock_route(start: Place, target: RouteTarget, *, dispatch: bool = True) -> Route:
    ic = load_params()["interception"]
    r = rng_for(
        "route",
        round(start.lon, 5),
        round(start.lat, 5),
        round(target.lon, 5),
        round(target.lat, 5),
    )
    sx, sy = geo.xy(start.lon, start.lat)
    tx, ty = geo.xy(target.lon, target.lat)
    walk_km = 0.0
    ex, ey = float(tx), float(ty)
    if target.access_type == "offroad":
        walk_km = float(r.uniform(0.25, ic["walk_last_leg"]["max_km"]))
        ang = np.arctan2(sy - ty, sx - tx) + r.uniform(-1.0, 1.0)
        ex, ey = tx + walk_km * 1000 * np.cos(ang), ty + walk_km * 1000 * np.sin(ang)
    x, y = _polyline(float(sx), float(sy), ex, ey, r)
    drive_km = _length_km(x, y)
    straight_km = float(np.hypot(ex - sx, ey - sy) / 1000)
    v = 45 + 25 * min(1.0, straight_km / 40)  # km/h: longer trips use faster roads
    track_km = min(1.0, drive_km) if target.access_type == "track" else 0.0
    drive_min = (drive_km - track_km) / v * 60 + track_km / ic["road_speeds_kmh"]["track"] * 60
    walk_min = walk_km / ic["walk_last_leg"]["speed_kmh"] * 60
    lon, lat = geo.lonlat(x, y)
    coords = [tuple(geo.point_coords(a, b)) for a, b in zip(lon, lat)]
    walk_from = None
    if walk_km:
        walk_from = len(coords) - 1
        coords.append(tuple(geo.point_coords(target.lon, target.lat)))
    return Route(
        coords=coords,
        dispatch_min=float(ic["dispatch_delay_min"]) if dispatch else 0.0,
        drive_min=round(drive_min, 1),
        walk_min=round(walk_min, 1),
        drive_km=round(drive_km, 2),
        walk_km=round(walk_km, 2),
        walk_from=walk_from,
    )


def _bearing(cx, cy, x, y):
    return np.degrees(np.arctan2(x - cx, y - cy)) % 360


def _angle_diff(a, b):
    return np.abs((a - b + 180) % 360 - 180)


def _ring_point(c: SPoint, ring: BaseGeometry, bearing_deg: float) -> SPoint:
    b = np.radians(bearing_deg)
    ray = LineString([(c.x, c.y), (c.x + 300_000 * np.sin(b), c.y + 300_000 * np.cos(b))])
    hit = ray.intersection(ring)
    if hit.is_empty:
        return c
    pts = list(hit.geoms) if isinstance(hit, MultiPoint) else [hit]
    return min(pts, key=c.distance)


def mock_checkpoints(zone_ll: BaseGeometry, origins: list[Place], k: int) -> CheckpointPlan:
    zone = geo.geom_to_metric(zone_ll)
    hull = zone.convex_hull if zone.geom_type != "Polygon" else zone
    ring = hull.buffer(RING_OFFSET_M).exterior
    c = hull.centroid
    r = rng_for("checkpoints", *[round(v, 3) for v in zone.bounds], *[o.name for o in origins])

    ox, oy = geo.xy([o.lon for o in origins], [o.lat for o in origins])
    base = _bearing(c.x, c.y, np.atleast_1d(ox), np.atleast_1d(oy))
    route_b = (
        base[:, None] + r.normal(0, APPROACH_SPREAD_DEG, (len(origins), ROUTES_PER_ORIGIN))
    ) % 360
    route_b = route_b.ravel()
    route_w = np.full(route_b.size, 1.0 / route_b.size)

    cand = np.arange(0, 360, CANDIDATE_STEP_DEG, dtype=float)
    covers = _angle_diff(cand[:, None], route_b[None, :]) <= COVER_HALF_ANGLE_DEG  # (cand, routes)
    own = covers.astype(float) @ route_w

    chosen, got = [], np.zeros(route_b.size, bool)
    for _ in range(min(k, cand.size)):
        gain = (covers & ~got).astype(float) @ route_w
        gain[chosen] = -1
        i = int(np.argmax(np.where(gain > 0, gain, -1 + own * 1e-3)))
        chosen.append(i)
        got |= covers[i]

    out, used_names = [], {}
    for rank, i in enumerate(chosen, start=1):
        p = _ring_point(c, ring, cand[i])
        lon, lat = geo.lonlat(p.x, p.y)
        j = int(np.argmin(_angle_diff(base, cand[i])))
        name = f"Road towards {origins[j].name} (mock)"
        used_names[name] = used_names.get(name, 0) + 1
        if used_names[name] > 1:
            name = f"{name[:-7]} #{used_names[name]} (mock)"
        share = float(own[i])
        road_class = "primary" if share >= 0.25 else "secondary" if share >= 0.1 else "tertiary"
        out.append(Checkpoint(float(lon), float(lat), rank, round(share, 4), name, road_class))
    return CheckpointPlan(checkpoints=out, coverage=round(float(route_w @ got), 4))
