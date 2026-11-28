"""synthetic radar contacts from a hidden 'truth' trajectory (demo + validation only)."""

from __future__ import annotations

from functools import lru_cache

import geopandas as gpd
import numpy as np
import shapely

from model import config as cfg
from model.filter import Obs
from model.simulate import LANDED_LT, SimResult, _countries
from model.wind import from_epoch

INSIDE_KM = 5.0
GAP_S = 1200  # second mark 20 min after the first
NOISE_H_M = 500.0
NOISE_Z_M = 200.0
SIGMA_KM = 1.5


@lru_cache(maxsize=1)
def _lt_metric():
    g = gpd.GeoSeries([_countries()["LTU"]], crs="EPSG:4326").to_crs(cfg.AREA_CRS).iloc[0]
    shapely.prepare(g)
    return g, g.boundary


def _depth_in_lt_km(lon, lat) -> np.ndarray:
    """distance inside lithuania (km); <= 0 outside."""
    poly, edge = _lt_metric()
    pts = gpd.GeoSeries(gpd.points_from_xy(lon, lat), crs="EPSG:4326").to_crs(cfg.AREA_CRS)
    x, y = pts.x.to_numpy(), pts.y.to_numpy()
    d = shapely.distance(edge, shapely.points(x, y)) / 1000.0
    return np.where(shapely.contains_xy(poly, x, y), d, -d)


def _first_mark_step(sim: SimResult, i: int) -> int | None:
    """first step >= INSIDE_KM inside lt at float altitude (fallback: during ascent)."""
    tr = sim.tracks[i]
    k = np.flatnonzero(np.isfinite(tr[:, 0]) & (sim.times >= sim.launch_time[i]) & (sim.times < sim.end_time[i]))
    if k.size == 0:
        return None
    depth = _depth_in_lt_km(tr[k, 0], tr[k, 1])
    floating = np.abs(tr[k, 2] - np.float32(sim.h_float[i])) < 0.5
    ascending = (~floating) & (np.cumsum(floating) == 0) & (tr[k, 2] > 0)
    for phase in (floating, ascending):
        ok = np.flatnonzero((depth >= INSIDE_KM) & phase)
        if ok.size:
            return int(k[ok[0]])
    return None


def _mark(sim: SimResult, i: int, k: int, rng: np.random.Generator) -> Obs:
    lon, lat, h = (float(v) for v in sim.tracks[i, k])
    lat_n = lat + rng.normal(0, NOISE_H_M) / 111320.0
    lon_n = lon + rng.normal(0, NOISE_H_M) / (111320.0 * np.cos(np.radians(lat)))
    return Obs(lon=round(float(lon_n), 5), lat=round(float(lat_n), 5), t=float(sim.times[k]),
               altitude_m=round(float(max(h + rng.normal(0, NOISE_Z_M), 0.0)), 0), sigma_km=SIGMA_KM,
               synthetic=True)


def obs_to_dict(o: Obs) -> dict:
    """same shape as api Observation / mocks.demo_observation."""
    return {"lat": o.lat, "lon": o.lon, "time": from_epoch(o.t), "altitude_m": o.altitude_m,
            "sigma_km": o.sigma_km, "synthetic": True}


def make_synthetic_radar(prior: SimResult, k: int = 2, seed: int = 0,
                         truth_sim: SimResult | None = None) -> tuple[list[Obs], dict]:
    """pick an lt-landed track (from truth_sim if given, else prior) as hidden truth and emit up to
    k noisy contacts. returns (marks, truth); truth is for validation only, never for the api."""
    src = truth_sim if truth_sim is not None else prior
    rng = np.random.default_rng(seed)
    cand = rng.permutation(np.flatnonzero(src.status == LANDED_LT))
    every = int(round(GAP_S / float(src.params.get("track_dt_s", src.params["dt_s"]))))
    for i in cand:
        k1 = _first_mark_step(src, int(i))
        if k1 is None:
            continue
        steps = [k1 + j * every for j in range(k)]
        steps = [s for s in steps if s < src.times.size and src.times[s] < src.end_time[i]]
        marks = [_mark(src, int(i), s, rng) for s in steps]
        truth = {"index": int(i), "from_prior": truth_sim is None,
                 "landing_lon": float(src.end_lon[i]), "landing_lat": float(src.end_lat[i]),
                 "landing_time": from_epoch(src.end_time[i]),
                 "mark_truth": [[float(src.tracks[i, s, 0]), float(src.tracks[i, s, 1]),
                                 float(src.tracks[i, s, 2])] for s in steps]}
        return marks, truth
    raise ValueError("no lt-landed track reaches 5 km inside lithuania while airborne")
