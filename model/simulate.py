"""monte carlo balloon drift: launch in belarus near the border, advect with era5 wind, land."""

from __future__ import annotations

import time as _time
from dataclasses import dataclass, field
from datetime import date as _date
from datetime import datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

import geopandas as gpd
import numpy as np
import shapely
from shapely.geometry import box

from model import config as cfg
from model.wind import WindField, get_wind_field

# stop statuses; -1 = still active (never left in a finished result)
ACTIVE = -1
LANDED_LT, LANDED_BY, LANDED_OTHER, LEFT_REGION, OUT_OF_TIME, MAX_FLIGHT = range(6)
STATUS_NAMES = ("landed_lt", "landed_by", "landed_other", "left_region", "out_of_time", "max_flight")

# flight phases
PENDING, ASCENT, FLOAT, DESCENT, DONE = range(5)

M_PER_DEG_LAT = 111320.0


@dataclass
class SimResult:
    date: str  # local date the night starts
    n: int
    seed: int
    params: dict
    times: np.ndarray  # [steps] unix seconds utc
    tracks: np.ndarray  # [n, steps, 3] float32 lon, lat, h; nan before launch, frozen after stop
    launch_lon: np.ndarray
    launch_lat: np.ndarray
    launch_time: np.ndarray  # unix s (snapped to the dt grid)
    end_lon: np.ndarray  # landing / stop position
    end_lat: np.ndarray
    end_time: np.ndarray
    status: np.ndarray  # int8, index into STATUS_NAMES
    w_up: np.ndarray
    h_float: np.ndarray
    t_float: np.ndarray
    w_down: np.ndarray
    min_airport_km: np.ndarray  # closest approach to vilnius airport along the track
    runtime_s: float = 0.0
    meta: dict = field(default_factory=dict)  # conditioning stats, all launch attempts

    @property
    def status_names(self) -> np.ndarray:
        return np.array(STATUS_NAMES)[self.status]

    def counts(self, all_launched: bool = False) -> dict[str, int]:
        st = self.meta["all_status"] if all_launched else self.status
        return {name: int((st == i).sum()) for i, name in enumerate(STATUS_NAMES)}

    @property
    def landed(self) -> np.ndarray:
        return self.status <= LANDED_OTHER


_LAST: SimResult | None = None


def get_last() -> SimResult | None:
    """last result of simulate_raw in this process (reused by the p4 filter)."""
    return _LAST


# --- geography ---

@lru_cache(maxsize=1)
def _countries() -> dict[str, shapely.Geometry]:
    """lt / by polygons in epsg:4326, prepared for fast point-in-polygon."""
    g = gpd.read_file(cfg.BORDERS_DIR / "lt_by.geojson").set_index("iso_a3").geometry
    out = {"LTU": g["LTU"], "BLR": g["BLR"]}
    for geom in out.values():
        shapely.prepare(geom)
    return out


@lru_cache(maxsize=1)
def border_line_m() -> shapely.Geometry:
    """full lt-by border line in cfg.AREA_CRS (metres)."""
    return gpd.read_file(cfg.BORDERS_DIR / "lt_by_border.geojson").to_crs(cfg.AREA_CRS).geometry.iloc[0]


@lru_cache(maxsize=1)
def launch_polygon_m() -> shapely.Geometry:
    """belarus ∩ buffer(border segment inside the bbox), in cfg.AREA_CRS."""
    bb = cfg.LAUNCH_SEGMENT_BBOX
    line = gpd.read_file(cfg.BORDERS_DIR / "lt_by_border.geojson").geometry.iloc[0]
    seg = line.intersection(box(bb["lon"][0], bb["lat"][0], bb["lon"][1], bb["lat"][1]))
    if seg.is_empty:
        raise ValueError(f"border segment bbox {bb} does not intersect the border")
    seg_m = gpd.GeoSeries([seg], crs="EPSG:4326").to_crs(cfg.AREA_CRS).iloc[0]
    by_m = gpd.GeoSeries([_countries()["BLR"]], crs="EPSG:4326").to_crs(cfg.AREA_CRS).iloc[0]
    poly = by_m.intersection(seg_m.buffer(cfg.LAUNCH_BUFFER_KM * 1000))
    shapely.prepare(poly)
    return poly


def launch_polygon_lonlat() -> shapely.Geometry:
    return gpd.GeoSeries([launch_polygon_m()], crs=cfg.AREA_CRS).to_crs("EPSG:4326").iloc[0]


def sample_launch_points(n: int, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """uniform rejection sampling inside the launch polygon -> lon, lat."""
    poly = launch_polygon_m()
    x0, y0, x1, y1 = poly.bounds
    xs, ys = [], []
    need = n
    while need > 0:
        m = max(4 * need, 1000)
        x = rng.uniform(x0, x1, m)
        y = rng.uniform(y0, y1, m)
        ok = shapely.contains_xy(poly, x, y)
        xs.append(x[ok][:need])
        ys.append(y[ok][:need])
        need -= int(min(ok.sum(), need))
    pts = gpd.GeoSeries(gpd.points_from_xy(np.concatenate(xs), np.concatenate(ys)), crs=cfg.AREA_CRS)
    pts = pts.to_crs("EPSG:4326")
    return pts.x.to_numpy(), pts.y.to_numpy()


# temporary override while only one wind day is cached: launches that finish before 23:00z
PARTIAL_WINDOW_LOCAL = ("17:00", "22:00")
PARTIAL_LABEL = "PARTIAL: 10-04 only, launch window truncated"


def launch_window_utc(night: str, window_local: tuple[str, str] | None = None) -> tuple[float, float]:
    """[start, end] unix seconds for the local launch window of the night starting on `night`."""
    tz = ZoneInfo(cfg.LOCAL_TZ)
    d = _date.fromisoformat(night)
    lo_s, hi_s = window_local or (cfg.LAUNCH_LOCAL_START, cfg.LAUNCH_LOCAL_END)
    lo, hi = time.fromisoformat(lo_s), time.fromisoformat(hi_s)
    start = datetime.combine(d, lo, tz)
    end = datetime.combine(d + timedelta(days=1) if hi <= lo else d, hi, tz)
    return start.timestamp(), end.timestamp()


# full launch window once wind covers the last launch + this margin (a partial next day is fine;
# flights still airborne when the wind ends stop as out_of_time and are counted)
PARTIAL_MARGIN_S = 4 * 3600


def needs_partial_window(night: str, wind: WindField | None = None) -> bool:
    """true if cached wind ends before last launch + PARTIAL_MARGIN_S (next utc day missing)."""
    wf = wind or get_wind_field()
    return wf.t_max < launch_window_utc(night)[1] + PARTIAL_MARGIN_S


def classify_landing(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    c = _countries()
    out = np.full(lon.shape, LANDED_OTHER, dtype=np.int8)
    out[shapely.contains_xy(c["BLR"], lon, lat)] = LANDED_BY
    out[shapely.contains_xy(c["LTU"], lon, lat)] = LANDED_LT
    return out


def _airport_km(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """local equirectangular distance to the airport (km); <0.5 % error at these ranges."""
    alon, alat = cfg.VILNIUS_AIRPORT
    dx = (lon - alon) * np.cos(np.radians(alat)) * M_PER_DEG_LAT
    dy = (lat - alat) * M_PER_DEG_LAT
    return np.hypot(dx, dy) / 1000.0


# --- simulation ---

def _time_grid(w0: float, w1: float, dt: float) -> np.ndarray:
    """fixed grid shared by all batches: window start .. window end + max flight."""
    t0 = np.floor(w0 / dt) * dt
    n_steps = int(np.ceil((w1 - t0 + cfg.MAX_FLIGHT_S) / dt)) + 1
    return t0 + dt * np.arange(n_steps)


@dataclass
class State:
    """per-particle integrator state, arrays of shape [n]. times are unix s on the dt grid."""

    lon: np.ndarray
    lat: np.ndarray
    h: np.ndarray
    phase: np.ndarray  # int8: PENDING/ASCENT/FLOAT/DESCENT/DONE
    status: np.ndarray  # int8: ACTIVE or a stop status
    launch_time: np.ndarray
    float_end: np.ndarray  # absolute end of the float phase (inf until float altitude is reached)
    end_time: np.ndarray  # nan while not stopped
    w_up: np.ndarray
    h_float: np.ndarray
    t_float: np.ndarray
    w_down: np.ndarray
    nu: np.ndarray  # ar(1) wind noise, m/s
    nv: np.ndarray
    min_airport_km: np.ndarray

    @property
    def n(self) -> int:
        return int(self.lon.size)


def noise_coeffs(dt: float) -> tuple[float, float]:
    """ar(1): noise = phi * noise + amp * N(0, 1); stationary std = WIND_NOISE_STD."""
    phi = float(np.exp(-dt / cfg.WIND_NOISE_TAU_S))
    return phi, float(np.sqrt(1 - phi**2) * cfg.WIND_NOISE_STD)


def integrate(wf: WindField, st: State, times: np.ndarray, k_start: int,
              rng: np.random.Generator, tracks: np.ndarray | None = None, stride: int = 1) -> int:
    """advance `st` in place over times[k_start:] (k_start must be a multiple of stride).
    tracks[:, j] gets the state at times[j * stride] (nan before launch, frozen after stop).
    returns the number of track entries used (exclusive end).
    times may decrease (dt < 0): backward integration. then launch_time = start of the reverse
    run (landing), 'ascent' climbs at w_up (pass the true descent rate), 'descent' sinks at
    w_down (pass the true ascent rate) and end_time is the reverse stop (launch) time."""
    dt = float(times[1] - times[0]) if times.size > 1 else float(cfg.DT_S)
    sgn = 1.0 if dt > 0 else -1.0
    adt = abs(dt)
    phi, amp = noise_coeffs(adt)
    n_steps = times.size
    n_rec = -(-n_steps // stride)

    def stop(idx, code, t):
        st.status[idx] = code
        st.phase[idx] = DONE
        st.end_time[idx] = t

    def record(j):
        if tracks is not None and j < n_rec:
            started = st.phase != PENDING
            tracks[started, j, 0] = st.lon[started]
            tracks[started, j, 1] = st.lat[started]
            tracks[started, j, 2] = st.h[started]

    for k in range(k_start, n_steps):
        t = times[k]
        st.phase[(st.phase == PENDING) & (sgn * (t - st.launch_time) >= 0)] = ASCENT
        if k % stride == 0:
            record(k // stride)  # state at times[k], before stepping
        act = np.flatnonzero((st.phase != PENDING) & (st.phase != DONE))

        if act.size:
            st.min_airport_km[act] = np.minimum(st.min_airport_km[act],
                                                _airport_km(st.lon[act], st.lat[act]))
            stop(act[sgn * (t - st.launch_time[act]) >= cfg.MAX_FLIGHT_S], MAX_FLIGHT, t)
            if not (wf.t_min <= t <= wf.t_max and wf.t_min <= t + dt <= wf.t_max):
                stop(act[st.phase[act] != DONE], OUT_OF_TIME, t)
            act = act[st.phase[act] != DONE]

        if act.size:
            # wind at the current position and height + correlated noise
            u, v = wf.uv(np.full(act.size, t), st.h[act], st.lon[act], st.lat[act])
            st.nu[act] = phi * st.nu[act] + amp * rng.standard_normal(act.size)
            st.nv[act] = phi * st.nv[act] + amp * rng.standard_normal(act.size)
            u = u + st.nu[act]
            v = v + st.nv[act]
            lat_a = st.lat[act]
            st.lat[act] = lat_a + v * dt / M_PER_DEG_LAT
            st.lon[act] = st.lon[act] + u * dt / (M_PER_DEG_LAT * np.cos(np.radians(lat_a)))

            # vertical phases
            p = st.phase[act]
            a = act[p == ASCENT]
            st.h[a] += st.w_up[a] * adt
            top = a[st.h[a] >= st.h_float[a]]
            st.h[top] = st.h_float[top]
            st.phase[top] = FLOAT
            st.float_end[top] = t + dt + sgn * st.t_float[top]

            f = act[st.phase[act] == FLOAT]
            st.phase[f[sgn * (t + dt - st.float_end[f]) >= 0]] = DESCENT

            d = act[p == DESCENT]
            st.h[d] -= st.w_down[d] * adt
            down = d[st.h[d] <= 0]
            st.h[down] = 0.0
            if down.size:
                stop(down, classify_landing(st.lon[down], st.lat[down]), t + dt)

            # leaving the wind/data region
            alive = act[st.phase[act] != DONE]
            out = alive[(st.lon[alive] < cfg.LON_MIN) | (st.lon[alive] > cfg.LON_MAX)
                        | (st.lat[alive] < cfg.LAT_MIN) | (st.lat[alive] > cfg.LAT_MAX)]
            stop(out, LEFT_REGION, t + dt)

        if (st.phase == DONE).all():
            j = -(-(k + 1) // stride)  # next stored entry gets the final positions
            record(j)
            return min(j + 1, n_rec)

    stop(np.flatnonzero(st.phase != DONE), MAX_FLIGHT, times[-1])  # grid exhausted
    return n_rec


def _run_batch(wf: WindField, rng: np.random.Generator, n: int, w0: float, w1: float,
               times: np.ndarray, med: float, sig: float, store_tracks: bool) -> dict:
    """simulate n fresh launches on `times`; returns per-particle arrays + tracks [n, used, 3]."""
    dt = float(cfg.DT_S)

    # per-particle draws (fixed order -> deterministic with the rng)
    lon0, lat0 = sample_launch_points(n, rng)
    t_launch_raw = rng.uniform(w0, w1, n)
    w_up = np.maximum(rng.normal(cfg.W_UP_MEAN, cfg.W_UP_STD, n), cfg.W_UP_MIN)
    h_float = rng.uniform(cfg.H_FLOAT_MIN, cfg.H_FLOAT_MAX, n)
    z = rng.standard_normal(n)
    t_float = med * np.exp(sig * z) if med > 0 else np.zeros(n)
    w_down = rng.uniform(cfg.W_DOWN_MIN, cfg.W_DOWN_MAX, n)
    k_launch = np.ceil((t_launch_raw - times[0]) / dt).astype(int)  # snap launch to the grid
    stride = int(cfg.TRACK_STRIDE)

    st = State(
        lon=lon0.copy(), lat=lat0.copy(), h=np.zeros(n),
        phase=np.full(n, PENDING, dtype=np.int8), status=np.full(n, ACTIVE, dtype=np.int8),
        launch_time=times[k_launch], float_end=np.full(n, np.inf), end_time=np.full(n, np.nan),
        w_up=w_up, h_float=h_float, t_float=t_float, w_down=w_down,
        nu=np.zeros(n), nv=np.zeros(n), min_airport_km=np.full(n, np.inf),
    )  # fmt: skip
    tracks = np.full((n, -(-times.size // stride), 3), np.nan, dtype=np.float32) if store_tracks else None
    k0 = int(k_launch.min()) // stride * stride
    used = integrate(wf, st, times, k0, rng, tracks, stride)
    assert (st.status != ACTIVE).all(), "particle without a final status"
    return dict(launch_lon=lon0, launch_lat=lat0, launch_time=st.launch_time, end_lon=st.lon,
                end_lat=st.lat, end_time=st.end_time, status=st.status, w_up=w_up,
                h_float=h_float, t_float=t_float, w_down=w_down, min_airport_km=st.min_airport_km,
                tracks=tracks[:, :used] if store_tracks else None, used=used)


_PER_PARTICLE = ("launch_lon", "launch_lat", "launch_time", "end_lon", "end_lat", "end_time",
                 "status", "w_up", "h_float", "t_float", "w_down", "min_airport_km")


def _pad_tracks(tr: np.ndarray, used: int) -> np.ndarray:
    """extend a finished batch's tracks to `used` steps by freezing the last position."""
    if tr.shape[1] >= used:
        return tr[:, :used]
    tail = np.repeat(tr[:, -1:, :], used - tr.shape[1], axis=1)
    return np.concatenate([tr, tail], axis=1)


def simulate_raw(
    date: str = "2025-10-04",
    n: int = 2000,
    seed: int = 42,
    t_float_median_s: float | None = None,
    t_float_sigma: float | None = None,
    wind: WindField | None = None,
    store_tracks: bool = True,
    launch_window_local: tuple[str, str] | None = None,
    conditioned: bool = True,
    max_batches: int = 6,
) -> SimResult:
    """conditioned=True: launch batches of n until n particles land in lt (cap max_batches),
    keep only those (wind-conditioned launch prior). conditioned=False: one batch, keep all."""
    global _LAST
    t_start = _time.perf_counter()
    wf = wind or get_wind_field()
    dt = float(cfg.DT_S)
    med = cfg.T_FLOAT_MEDIAN_S if t_float_median_s is None else float(t_float_median_s)
    sig = cfg.T_FLOAT_SIGMA if t_float_sigma is None else float(t_float_sigma)
    w0, w1 = launch_window_utc(date, launch_window_local)
    times = _time_grid(w0, w1, dt)

    kept: list[dict] = []
    all_lon, all_lat, all_status = [], [], []
    n_kept = n_launched = 0
    batches = 0
    for b in range(max_batches if conditioned else 1):
        rng = np.random.default_rng([seed, b])  # independent, reproducible stream per batch
        r = _run_batch(wf, rng, n, w0, w1, times, med, sig, store_tracks)
        batches += 1
        n_launched += n
        all_lon.append(r["launch_lon"])
        all_lat.append(r["launch_lat"])
        all_status.append(r["status"])
        idx = np.flatnonzero(r["status"] == LANDED_LT)[: n - n_kept] if conditioned else np.arange(n)
        part = {k: r[k][idx] for k in _PER_PARTICLE}
        part["tracks"] = r["tracks"][idx] if store_tracks else None
        part["used"] = r["used"]
        kept.append(part)
        n_kept += idx.size
        if n_kept >= n:
            break

    used = max(p["used"] for p in kept)
    out = {k: np.concatenate([p[k] for p in kept]) for k in _PER_PARTICLE}
    if store_tracks:
        tracks = np.concatenate([_pad_tracks(p["tracks"], used) for p in kept])
    else:
        tracks = np.empty((n_kept, 0, 3), np.float32)
    all_status_a = np.concatenate(all_status)
    n_lt_total = int((all_status_a == LANDED_LT).sum())

    res = SimResult(
        date=date, n=n_kept, seed=seed,
        params=dict(t_float_median_s=med, t_float_sigma=sig, dt_s=dt,
                    wind_noise_std=cfg.WIND_NOISE_STD, wind_noise_tau_s=cfg.WIND_NOISE_TAU_S,
                    w_up=(cfg.W_UP_MEAN, cfg.W_UP_STD, cfg.W_UP_MIN),
                    h_float=(cfg.H_FLOAT_MIN, cfg.H_FLOAT_MAX),
                    w_down=(cfg.W_DOWN_MIN, cfg.W_DOWN_MAX), max_flight_s=cfg.MAX_FLIGHT_S,
                    launch_buffer_km=cfg.LAUNCH_BUFFER_KM, launch_bbox=cfg.LAUNCH_SEGMENT_BBOX,
                    launch_window_local=launch_window_local
                    or (cfg.LAUNCH_LOCAL_START, cfg.LAUNCH_LOCAL_END),
                    conditioned=conditioned, wind_range=(wf.t_min, wf.t_max),
                    window_utc=(w0, w1), grid_start=float(times[0]), grid_steps=int(times.size),
                    track_stride=int(cfg.TRACK_STRIDE), track_dt_s=dt * cfg.TRACK_STRIDE),
        times=times[:: cfg.TRACK_STRIDE][:used], tracks=tracks,
        runtime_s=_time.perf_counter() - t_start,
        meta=dict(conditioned=conditioned, n_requested=n, batches=batches,
                  n_launched_total=n_launched, n_lt_total=n_lt_total,
                  viability=n_lt_total / n_launched, shortfall=max(0, n - n_kept),
                  all_launch_lon=np.concatenate(all_lon), all_launch_lat=np.concatenate(all_lat),
                  all_status=all_status_a),
        **out,
    )
    _LAST = res
    return res


def border_distance_km(lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """distance (km) from points to the full lt-by border line, in cfg.AREA_CRS."""
    if len(lon) == 0:
        return np.empty(0)
    pts = gpd.GeoSeries(gpd.points_from_xy(lon, lat), crs="EPSG:4326").to_crs(cfg.AREA_CRS)
    return pts.distance(border_line_m()).to_numpy() / 1000.0
