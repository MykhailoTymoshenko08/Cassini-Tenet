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


def backtrack(lon: float, lat: float, t_find: float | None, n: int = 5000, seed: int = 0,
              wind: WindField | None = None, night: str | None = None,
              land_window: tuple[float, float] | None = None, n_tracks: int = N_TRACKS) -> BacktrackResult:
    """n reverse trajectories from the find; keeps launches inside belarus.
    t_find: when the cargo was found (landing happened before it). with t_find None, pass `night`
    and `land_window` (unix s): landing times are then sampled uniformly inside that window."""
    t0_run = _time.perf_counter()
    wf = wind or get_wind_field()
    rng = np.random.default_rng(seed)
    if t_find is None and (night is None or land_window is None):
        raise ValueError("without a find time, pass night and land_window")
    night = night or night_of(t_find)
    w0, w1 = launch_window_utc(night)
    dt = float(cfg.DT_S)
    stride = int(cfg.TRACK_STRIDE)

    # landing time prior: uniform between window start + 30 min and the latest possible landing
    if land_window is not None:
        t_lo, t_hi = land_window[0], min(land_window[1], wf.t_max)
    else:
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
                               _time.perf_counter() - t0_run)  # fmt: skip

    w = w_raw[by] / w_raw[by].sum()
    blon, blat = st.lon[by], st.lat[by]
    by_m = _by_metric()
    cm = {lv: pp._as_area(g.intersection(by_m)) for lv, g in pp.contours_points_metric(blon, blat, w).items()}
    clon, clat = float(w @ blon), float(w @ blat)
    dlon, dlat = _densest_centre(cm[0.5], clon, clat)
    params.update(
        launch_centroid=[round(clon, 5), round(clat, 5)],
        launch_centre_dense=[round(dlon, 5), round(dlat, 5)],
        area80_km2=round(pp.area_km2(cm[0.8]), 1),
        area_km2={str(lv): round(pp.area_km2(g), 1) for lv, g in cm.items()},
        centroid_to_border_km=round(float(border_distance_km(np.array([clon]), np.array([clat]))[0]), 1),
        nearest_by_town=nearest_by_town(clon, clat),
        flight_h_median=round(float(np.median(t_land[by] - launch_t[by]) / 3600), 2),
    )
    return BacktrackResult(
        night=night, find=(lon, lat, t_find), n=n, seed=seed, launch_lon=blon, launch_lat=blat,
        launch_time=launch_t[by], landing_time=t_land[by], weight=w, contours_m=cm, params=params,
        tracks_sample=_reverse_tracks(tracks, rec_times, by, t_land, launch_t, k=n_tracks, seed=seed),
        runtime_s=_time.perf_counter() - t0_run,
    )


def _densest_centre(core_m, lon0: float, lat0: float) -> tuple[float, float]:
    """centre of the densest launch area: centroid of the largest part of the 50% zone
    (falls back to the weighted mean when the zone is empty)."""
    parts = list(getattr(core_m, "geoms", [core_m]))
    parts = [p for p in parts if not p.is_empty]
    if not parts:
        return lon0, lat0
    c = pp.geom_to_lonlat(max(parts, key=lambda p: p.area).centroid)
    return float(c.x), float(c.y)


# --- dict / geojson entry point (POST /finds) ----------------------------------------

FIND_N_TRACKS = 30
NIGHT_LAND_LOCAL = ("17:00", "04:00")  # landing-time window when the find has no time


def _parse_time(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def night_land_window(night: str) -> tuple[float, float]:
    """17:00 local of `night` -> 04:00 local next day, as unix seconds."""
    tz = ZoneInfo(cfg.LOCAL_TZ)
    d = date.fromisoformat(night)
    (h0, m0), (h1, m1) = (map(int, x.split(":")) for x in NIGHT_LAND_LOCAL)
    a = datetime(d.year, d.month, d.day, h0, m0, tzinfo=tz)
    b = datetime(d.year, d.month, d.day, h1, m1, tzinfo=tz) + timedelta(days=1)
    return a.timestamp(), b.timestamp()


def default_night(wf: WindField | None = None) -> str | None:
    """incident night for a find without a time: the first demo night (params.yaml) whose landing
    window is inside the loaded era5, else the first such night among era5.dates."""
    from core.config import load_params

    wf = wf or get_wind_field()
    cands = [n["night"] for n in load_params().get("demo_nights", [])] + list(cfg.DATES)
    for night in cands:
        a, b = night_land_window(night)
        if wf.t_min <= a and b <= wf.t_max:
            return night
    for night in cands:  # partial cover: landing window at least starts inside the wind
        a, _ = night_land_window(night)
        if wf.t_min <= a <= wf.t_max:
            return night
    return None


def _empty_find_result(n: int, warning: str, **meta) -> dict:
    return {"launch_heatmap": {"type": "FeatureCollection", "features": []},
            "launch_contours": {"type": "FeatureCollection", "features": []},
            "launch_centroid": None, "tracks_sample": [],
            "meta": {"n": n, "n_in_belarus": 0, "n_lost": n, "warning": warning, **meta}}


def backtrack_find(find: dict, n: int = 800, seed: int = 42) -> dict:
    """launch areas for a found cargo, as geojson-ready dicts ([lon, lat] coordinates).

    find: {"lon": float, "lat": float, "time": iso 8601 utc string or None, "night": optional
    yyyy-mm-dd}. with time None, landing times are uniform over 17:00-04:00 local of the night
    (`night`, else default_night()). reuses backtrack(): reverse integration (dt = -60 s) with the
    forward model's float altitude U(4000, 6000) m, ascent/float/descent durations and wind noise.
    meta: n, n_in_belarus, n_lost (left the era5 region or time range), n_elsewhere (reverse run
    reached the ground outside belarus), night, landing_window, runtime_s, warning."""
    from shapely.geometry import mapping

    from model.simulate import LANDED_LT, LANDED_OTHER

    lon, lat = float(find["lon"]), float(find["lat"])
    t_find = _parse_time(find["time"]) if find.get("time") else None
    wf = get_wind_field()
    if not (cfg.LON_MIN <= lon <= cfg.LON_MAX and cfg.LAT_MIN <= lat <= cfg.LAT_MAX):
        return _empty_find_result(n, f"find outside the era5 region {cfg.REGION}")
    night = find.get("night") or (night_of(t_find) if t_find is not None else default_night(wf))
    if night is None:
        return _empty_find_result(n, "no night in the loaded era5 covers a 17:00-04:00 landing window")
    land_window = None if t_find is not None else night_land_window(night)
    try:
        bt = backtrack(lon, lat, t_find, n=n, seed=seed, wind=wf, night=night, land_window=land_window,
                       n_tracks=FIND_N_TRACKS)
    except FindOutsideWind as e:
        return _empty_find_result(n, str(e), night=night)

    p = bt.params
    c = p["reverse_status_counts"]
    n_lost = c[REV_NAMES[LEFT_REGION]] + c[REV_NAMES[OUT_OF_TIME]] + c[REV_NAMES[MAX_FLIGHT]]
    meta = {"n": n, "n_in_belarus": int(p["n_launch_in_by"]), "n_lost": int(n_lost),
            "n_elsewhere": int(c[REV_NAMES[LANDED_LT]] + c[REV_NAMES[LANDED_OTHER]]),
            "status_counts": c, "night": night, "landing_window": p["landing_window"],
            "find_time": find.get("time"), "runtime_s": round(bt.runtime_s, 2)}
    if "warning" in p:
        meta["warning"] = p["warning"]
    if bt.launch_lon.size == 0:
        return _empty_find_result(n, p.get("warning", "no launch inside belarus"), **{k: v for k, v in meta.items()
                                                                                  if k not in ("n", "warning")})

    heat = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(float(x), 5), round(float(y), 5)]},
             "properties": {"w": round(float(w), 6)}}
            for x, y, w in zip(bt.launch_lon, bt.launch_lat, bt.weight)]
    cl = bt.contours_lonlat()
    contours = [{"type": "Feature", "geometry": mapping(cl[lv]),
                 "properties": {"level": int(round(lv * 100)), "area_km2": round(pp.area_km2(bt.contours_m[lv]), 1)}}
                for lv in (0.5, 0.8)]
    dx, dy = p["launch_centre_dense"]
    tracks = [[[round(float(a), 5), round(float(b), 5)] for a, b in t["coordinates"][::-1]] for t in bt.tracks_sample]
    return {
        "launch_heatmap": {"type": "FeatureCollection", "features": heat},
        "launch_contours": {"type": "FeatureCollection", "features": contours},
        "launch_centroid": {"lon": dx, "lat": dy},
        "tracks_sample": tracks,  # each ordered from the find back to the launch
        "meta": meta,
    }
