"""back-trajectories: from a found cargo back to likely launch points (reverse integration)."""

from __future__ import annotations

import time as _time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

import geopandas as gpd
import numpy as np

from model import config as cfg
from model import postprocess as pp
from model.simulate import (
    ACTIVE, LANDED_BY, LANDED_LT, LANDED_OTHER, LEFT_REGION, MAX_FLIGHT, OUT_OF_TIME, PENDING,
    STATUS_NAMES, State, border_distance_km, integrate, launch_window_utc, needs_partial_window,
)
from model.wind import WindField, from_epoch, get_wind_field

FIND_JITTER_M = 300.0  # landing point uncertainty around the find
MIN_FLIGHT_AFTER_WINDOW_S = 1800  # earliest landing = launch window start + 30 min
OUTSIDE_WINDOW_WEIGHT = 0.1  # soft launch-time prior
N_TRACKS = 40
M_PER_DEG_LAT = 111320.0

# reverse statuses: the engine's "landed_*" means the reverse run reached the ground = launch
REV_NAMES = {LANDED_LT: "launch_in_lt", LANDED_BY: "launch_in_by", LANDED_OTHER: "launch_other",
             LEFT_REGION: "left_region", OUT_OF_TIME: "out_of_time", MAX_FLIGHT: "max_flight"}


class FindOutsideWind(Exception):
    """no cached wind covers the night of the find."""


@dataclass
class BacktrackResult:
    night: str
    find: tuple[float, float, float]  # lon, lat, unix time
    n: int
    seed: int
    launch_lon: np.ndarray  # belarus launches only
    launch_lat: np.ndarray
    launch_time: np.ndarray
    landing_time: np.ndarray
    weight: np.ndarray  # normalised, soft launch-time prior
    contours_m: dict  # level -> metric geometry
    params: dict
    tracks_sample: list[dict] = field(repr=False)
    runtime_s: float = 0.0

    def contours_lonlat(self) -> dict:
        return {lv: pp._as_area(pp.geom_to_lonlat(g)) for lv, g in self.contours_m.items()}


def night_of(t_unix: float) -> str:
    """evening date of the night containing t (local time minus 12 h), like the api mock."""
    return (datetime.fromtimestamp(t_unix, ZoneInfo(cfg.LOCAL_TZ)) - timedelta(hours=12)).date().isoformat()


@lru_cache(maxsize=1)
def _by_towns():
    path = cfg.BORDERS_DIR / "towns_lt_by.geojson"
    if not path.exists():
        return None
    t = gpd.read_file(path)
    return t[t["adm0_a3"] == "BLR"].to_crs(cfg.AREA_CRS)


@lru_cache(maxsize=1)
def _by_metric():
    """belarus polygon in cfg.AREA_CRS: launch zones are clipped to it (smoothing leaks across borders)."""
    from model.simulate import _countries

    return gpd.GeoSeries([_countries()["BLR"]], crs="EPSG:4326").to_crs(cfg.AREA_CRS).iloc[0]


def nearest_by_town(lon: float, lat: float) -> dict | None:
    """nearest belarus town in natural earth 10m (coarse: large towns only)."""
    t = _by_towns()
    if t is None or t.empty:
        return None
    p = gpd.GeoSeries(gpd.points_from_xy([lon], [lat]), crs="EPSG:4326").to_crs(cfg.AREA_CRS).iloc[0]
    d = t.distance(p) / 1000
    i = d.idxmin()
    return {"name": str(t.loc[i, "name"]), "distance_km": round(float(d[i]), 1),
            "source": "natural earth 10m populated places (large towns only)"}


def _reverse_tracks(tracks, times, idx, landing_time, launch_time, k=N_TRACKS, step_s=300,
                    seed=0) -> list[dict]:
    """k reverse tracks as forward-ordered polylines (launch -> find), ~5 min per point."""
    if idx.size == 0:
        return []
    pick = np.sort(np.random.default_rng(seed).choice(idx, size=min(k, idx.size), replace=False))
    every = max(1, int(round(step_s / abs(times[1] - times[0]))))
    out = []
    for i in pick:
        ok = np.isfinite(tracks[i, :, 0]) & (times <= landing_time[i]) & (times >= launch_time[i])
        js = np.flatnonzero(ok)[::every][::-1]  # oldest first
        out.append({"id": int(i), "coordinates": np.round(tracks[i, js, :2].astype(float), 5).tolist(),
                    "times": [int(t) for t in times[js]]})
    return out


def backtrack(lon: float, lat: float, t_find: float, n: int = 5000, seed: int = 0,
              wind: WindField | None = None) -> BacktrackResult:
    """n reverse trajectories from the find; keeps launches inside belarus."""
    t0_run = _time.perf_counter()
    wf = wind or get_wind_field()
    rng = np.random.default_rng(seed)
    night = night_of(t_find)
    w0, w1 = launch_window_utc(night)
    dt = float(cfg.DT_S)
    stride = int(cfg.TRACK_STRIDE)

    # landing time prior: uniform between window start + 30 min and the latest possible landing
    t_lo = w0 + MIN_FLIGHT_AFTER_WINDOW_S
    t_hi = min(t_find, w1 + cfg.MAX_FLIGHT_S, wf.t_max)
    if t_hi <= max(t_lo, wf.t_min):
        raise FindOutsideWind(
            f"no wind for the night of the find ({night}): cached ERA5 "
            f"{from_epoch(wf.t_min)}..{from_epoch(wf.t_max)}, landing window {from_epoch(t_lo)}..{from_epoch(t_hi)}")
    t_land_raw = rng.uniform(max(t_lo, wf.t_min), t_hi, n)

    # reverse grid (decreasing): snap each landing down to the grid
    t_start = np.floor(t_land_raw.max() / dt) * dt
    t_end = max(np.floor((t_land_raw.min() - cfg.MAX_FLIGHT_S) / dt) * dt, np.ceil(wf.t_min / dt) * dt)
    times = t_start - dt * np.arange(int((t_start - t_end) / dt) + 1)
    k_land = np.ceil((t_start - t_land_raw) / dt).astype(int)
    k_land = np.minimum(k_land, times.size - 1)
    t_land = times[k_land]

    # per-particle physics, true meaning; swapped rates for the reverse engine
    w_up = np.maximum(rng.normal(cfg.W_UP_MEAN, cfg.W_UP_STD, n), cfg.W_UP_MIN)
    h_float = rng.uniform(cfg.H_FLOAT_MIN, cfg.H_FLOAT_MAX, n)
    med, sig = cfg.T_FLOAT_MEDIAN_S, cfg.T_FLOAT_SIGMA
    t_float = med * np.exp(sig * rng.standard_normal(n)) if med > 0 else np.zeros(n)
    w_down = rng.uniform(cfg.W_DOWN_MIN, cfg.W_DOWN_MAX, n)
    jy = rng.normal(0, FIND_JITTER_M, n) / M_PER_DEG_LAT
    jx = rng.normal(0, FIND_JITTER_M, n) / (M_PER_DEG_LAT * np.cos(np.radians(lat)))

    st = State(
        lon=lon + jx, lat=lat + jy, h=np.zeros(n),
        phase=np.full(n, PENDING, dtype=np.int8), status=np.full(n, ACTIVE, dtype=np.int8),
        launch_time=t_land, float_end=np.full(n, -np.inf), end_time=np.full(n, np.nan),
        w_up=w_down.copy(), h_float=h_float, t_float=t_float, w_down=w_up.copy(),
        nu=rng.normal(0, cfg.WIND_NOISE_STD, n), nv=rng.normal(0, cfg.WIND_NOISE_STD, n),
        min_airport_km=np.full(n, np.inf),
    )  # fmt: skip
    tracks = np.full((n, -(-times.size // stride), 3), np.nan, dtype=np.float32)
    k0 = int(k_land.min()) // stride * stride
    used = integrate(wf, st, times, k0, rng, tracks, stride)
    rec_times = times[::stride][:used]
    tracks = tracks[:, :used]

    status = st.status
    by = np.flatnonzero(status == LANDED_BY)
    launch_t = st.end_time
    in_window = (launch_t >= w0) & (launch_t <= w1)
    w_raw = np.where(in_window, 1.0, OUTSIDE_WINDOW_WEIGHT)

    counts = {REV_NAMES[c]: int((status == c).sum()) for c in REV_NAMES}
    params = {
        "night": night, "n_back": n, "n_launch_in_by": int(by.size),
        "share_in_belarus_all": round(by.size / n, 4),
        "reverse_status_counts": counts,
        "landing_window": [from_epoch(max(t_lo, wf.t_min)), from_epoch(t_hi)],
        "launch_window_local": [cfg.LAUNCH_LOCAL_START, cfg.LAUNCH_LOCAL_END],
        "share_launch_in_window_by": round(float(in_window[by].mean()), 4) if by.size else 0.0,
        "t_float_median_s": med, "t_float_sigma": sig,
        "wind_range": [from_epoch(wf.t_min), from_epoch(wf.t_max)],
        "partial_wind": bool(needs_partial_window(night, wf)),
    }
    if by.size < 50:
        params["warning"] = f"only {by.size} of {n} back-trajectories reach the ground in Belarus"
    if by.size == 0:
        return BacktrackResult(night, (lon, lat, t_find), n, seed, *(np.empty(0),) * 5, {}, params, [],
                               _time.perf_counter() - t0_run)

    w = w_raw[by] / w_raw[by].sum()
    blon, blat = st.lon[by], st.lat[by]
    by_m = _by_metric()
    cm = {lv: pp._as_area(g.intersection(by_m)) for lv, g in pp.contours_points_metric(blon, blat, w).items()}
    clon, clat = float(w @ blon), float(w @ blat)
    params.update(
        launch_centroid=[round(clon, 5), round(clat, 5)],
        area80_km2=round(pp.area_km2(cm[0.8]), 1),
        area_km2={str(lv): round(pp.area_km2(g), 1) for lv, g in cm.items()},
        centroid_to_border_km=round(float(border_distance_km(np.array([clon]), np.array([clat]))[0]), 1),
        nearest_by_town=nearest_by_town(clon, clat),
        flight_h_median=round(float(np.median(t_land[by] - launch_t[by]) / 3600), 2),
    )
    return BacktrackResult(
        night=night, find=(lon, lat, t_find), n=n, seed=seed, launch_lon=blon, launch_lat=blat,
        launch_time=launch_t[by], landing_time=t_land[by], weight=w, contours_m=cm, params=params,
        tracks_sample=_reverse_tracks(tracks, rec_times, by, t_land, launch_t, seed=seed),
        runtime_s=_time.perf_counter() - t0_run,
    )
