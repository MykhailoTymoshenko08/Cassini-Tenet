"""Deterministic synthetic trajectories. NOT a forecast.

Landing cloud: elongated along a south-east -> north-west drift, launched inside Belarus and
landing between the border and Vilnius. Same (night, seed, n) -> same particles.

TODO(real): replaced by RealModelAdapter (ERA5/IFS Monte Carlo, particle filter, back-traj).
"""

from __future__ import annotations

import hashlib
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

import numpy as np

from api.v1.schemas import Find, Observation
from api.v1.services.geo import dist_point_segment, lonlat, xy
from api.v1.services.model_adapter import (
    NightNotAvailable,
    ParticleSet,
    SimulationResult,
    to_datetime64,
)
from core.config import load_params


def stable_int(*key) -> int:
    h = hashlib.sha256("|".join(map(str, key)).encode()).digest()
    return int.from_bytes(h[:4], "little") & 0x7FFFFFFF


def rng_for(*key) -> np.random.Generator:
    return np.random.default_rng(stable_int(*key))


def default_seed(*key) -> int:
    return stable_int("seed", *key)


@lru_cache(maxsize=128)
def scenario(night: date) -> dict:
    """Night-level mock 'weather': drift direction, landing centre, spread, speed."""
    r = rng_for("scenario", night.isoformat())
    return {
        "bearing_deg": float(r.uniform(292, 318)),  # direction of travel, clockwise from N
        "center_lon": float(r.uniform(25.30, 25.52)),
        "center_lat": float(r.uniform(54.52, 54.66)),
        "sig_along_m": float(r.uniform(7.5, 9.0) * 1000),
        "sig_across_m": float(r.uniform(2.2, 2.6) * 1000),
        "speed_ms": float(r.uniform(8.0, 12.0)),
    }


def _axes(bearing_deg) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    b = np.radians(bearing_deg)
    return np.sin(b), np.cos(b), np.cos(b), -np.sin(b)  # along (ex, ey), across (nx, ny)


def _tz() -> ZoneInfo:
    return ZoneInfo(load_params()["timezone"])


def _launch_times(night: date, n: int, r: np.random.Generator) -> np.ndarray:
    lo, hi = load_params()["balloon"]["launch"]["time_local"]
    start = datetime.combine(night, time.fromisoformat(lo), _tz())
    end = datetime.combine(night + timedelta(days=1), time.fromisoformat(hi), _tz())
    s = r.uniform(start.timestamp(), end.timestamp(), n)
    return s.astype("int64").astype("datetime64[s]")


def _flight_seconds(dist_m: np.ndarray, speed_ms: float, r: np.random.Generator) -> np.ndarray:
    b = load_params()["balloon"]
    n = dist_m.size
    alt = r.uniform(4000, 5500, n)
    a = b["ascent_rate_ms"]
    ascent = alt / np.clip(r.normal(a["mean"], a["std"], n), *a["clip"])
    descent = alt / r.uniform(*b["flight"]["descent_rate_ms"], n)
    cruise = dist_m / np.clip(r.normal(speed_ms, speed_ms * 0.1, n), 3, None)
    return ascent + cruise + descent


def _crossed_airport(lx, ly, x, y) -> np.ndarray:
    ap = load_params()["airport"]
    ax, ay = xy(ap["lon"], ap["lat"])
    return dist_point_segment(ax, ay, lx, ly, x, y) <= ap["buffer_km"] * 1000


EARLIEST_NIGHT = date(2023, 1, 1)
FORECAST_DAYS = 7


def check_night(night: date) -> None:
    if not EARLIEST_NIGHT <= night <= date.today() + timedelta(days=FORECAST_DAYS):
        raise NightNotAvailable(
            f"no data for night {night} (mock serves {EARLIEST_NIGHT} to today + {FORECAST_DAYS} days)"
        )


def simulate(night: date, n: int, seed: int, params: dict) -> SimulationResult:
    check_night(night)
    sc = scenario(night)
    r = np.random.default_rng(seed)
    ex, ey, nx, ny = _axes(sc["bearing_deg"])
    cx, cy = xy(sc["center_lon"], sc["center_lat"])
    sa, sx = sc["sig_along_m"], sc["sig_across_m"]

    comp = r.choice(3, size=n, p=[0.84, 0.10, 0.06])  # main cloud, downwind tail, short flights
    a = np.where(comp == 1, 12_000 + np.abs(r.normal(0, 1.6 * sa, n)), r.normal(0, sa, n))
    c = r.normal(0, np.where(comp == 1, 1.6 * sx, sx), n)
    x, y = cx + a * ex + c * nx, cy + a * ey + c * ny

    # launch points upwind (inside Belarus for most particles)
    dist = r.uniform(35_000, 75_000, n)
    jitter = np.radians(r.normal(0, 4, n))
    back = np.radians(sc["bearing_deg"] + 180) + jitter
    lx, ly = x + dist * np.sin(back), y + dist * np.cos(back)

    short = comp == 2  # launched near the border, short hop (some fall back in Belarus)
    k = int(short.sum())
    lx[short] = cx - ex * r.uniform(40_000, 70_000, k) + nx * r.normal(0, 8_000, k)
    ly[short] = cy - ey * r.uniform(40_000, 70_000, k) + ny * r.normal(0, 8_000, k)
    hop = r.uniform(3_000, 15_000, k)
    x[short], y[short] = lx[short] + ex * hop, ly[short] + ey * hop
    dist[short] = hop

    launched = _launch_times(night, n, r)
    landed = launched + _flight_seconds(dist, sc["speed_ms"], r).astype("int64").astype(
        "timedelta64[s]"
    )
    lon, lat = lonlat(x, y)
    llon, llat = lonlat(lx, ly)
    ps = ParticleSet(
        lon=lon, lat=lat, landed_at=landed, launched_at=launched, launch_lon=llon, launch_lat=llat,
        crossed_airport=_crossed_airport(lx, ly, x, y),
    )  # fmt: skip
    return SimulationResult.from_particles(
        ps, kind="forward", night=night, seed=seed, source="mock", synthetic=False, params=params
    )


def _systematic(w: np.ndarray, n: int, r: np.random.Generator) -> np.ndarray:
    pos = (r.random() + np.arange(n)) / n
    return np.minimum(np.searchsorted(np.cumsum(w), pos), w.size - 1)


DESCENT_S = 600.0  # mock: time from a "far" contact to landing


def assimilate(prior: SimulationResult, obs: Observation) -> SimulationResult:
    """Mock particle filter: weight by distance to the contact, shrink the zone downwind of it."""
    p = prior.particles
    if p is None:
        raise ValueError("mock assimilation needs particles")
    n = len(p)
    r = rng_for("assimilate", prior.seed, obs.lat, obs.lon, obs.time.isoformat(), obs.sigma_km)
    ox, oy = xy(obs.lon, obs.lat)
    t_obs = to_datetime64(obs.time).astype("int64")
    x, y = xy(p.lon, p.lat)
    sc = scenario(prior.night)

    if p.launch_lon is not None and p.launched_at is not None and p.landed_at is not None:
        lx, ly = xy(p.launch_lon, p.launch_lat)
        t0, t1 = p.launched_at.astype("int64"), p.landed_at.astype("int64")
        f = np.clip((t_obs - t0) / np.maximum(t1 - t0, 1), 0, 1)
        px, py = lx + f * (x - lx), ly + f * (y - ly)
        remain_s = np.maximum(t1 - t_obs, 0).astype(float)
    else:
        px, py, t0, remain_s = x, y, None, np.zeros(n)

    sig = obs.sigma_km * 1000
    logw = np.log(np.maximum(p.weight, 1e-300)) - ((px - ox) ** 2 + (py - oy) ** 2) / (2 * sig**2)
    w = np.exp(logw - logw.max())
    w /= w.sum()

    # a contact far from every simulated track (> 3 sigma) is read as a balloon about to land:
    # no remaining drift, the zone forms around the contact itself
    far = float(np.min(np.hypot(px - ox, py - oy))) > 3 * sig
    rx, ry = (0.0, 0.0) if far else (float(w @ (x - px)), float(w @ (y - py)))
    remain_m = float(np.hypot(rx, ry))
    if remain_m > 100:
        ex, ey = rx / remain_m, ry / remain_m
        nx, ny = ey, -ex
    else:
        ex, ey, nx, ny = _axes(sc["bearing_deg"])
    s_along = max(0.9 * obs.sigma_km, 0.08 * remain_m / 1000) * 1000
    s_across = max(0.4 * obs.sigma_km, 0.035 * remain_m / 1000) * 1000

    idx = _systematic(w, n, r)
    a, c = r.normal(0, s_along, n), r.normal(0, s_across, n)
    nxp, nyp = ox + rx + a * ex + c * nx, oy + ry + a * ey + c * ny

    tau = DESCENT_S if far else float(w @ remain_s)
    landed = (t_obs + np.maximum(tau * (1 + r.normal(0, 0.1, n)), 60)).astype("int64")
    lon, lat = lonlat(nxp, nyp)
    crossed = None  # recomputed: launch -> NEW landing (the old track may not apply any more)
    if p.launch_lon is not None:
        lx2, ly2 = xy(p.launch_lon[idx], p.launch_lat[idx])
        crossed = _crossed_airport(lx2, ly2, nxp, nyp)
    ps = ParticleSet(
        lon=lon, lat=lat,
        landed_at=landed.astype("datetime64[s]"),
        launched_at=None if p.launched_at is None else p.launched_at[idx],
        launch_lon=None if p.launch_lon is None else p.launch_lon[idx],
        launch_lat=None if p.launch_lat is None else p.launch_lat[idx],
        crossed_airport=crossed,
    )  # fmt: skip
    return SimulationResult.from_particles(
        ps, kind="forward", night=prior.night, seed=prior.seed, source="mock",
        synthetic=prior.synthetic or obs.synthetic, params=prior.params,
    )  # fmt: skip


def night_of(t: datetime) -> date:
    """Evening date of the night containing t (night = 18:00 local to 08:00 next day)."""
    return (t.astimezone(_tz()) - timedelta(hours=12)).date()


def backtrack(find: Find, n: int, seed: int) -> SimulationResult:
    t = find.time or _night_midpoint(getattr(find, "night", None))  # no find time: mid-night landing
    night = night_of(t)
    sc = scenario(night)
    r = np.random.default_rng(seed)
    fx, fy = xy(find.lon, find.lat)
    back = np.radians(sc["bearing_deg"] + 180 + r.normal(0, 7, n))
    dist = r.triangular(28_000, 50_000, 95_000, n)
    lx, ly = fx + dist * np.sin(back), fy + dist * np.cos(back)
    t_find = to_datetime64(t).astype("int64")
    launched = (t_find - _flight_seconds(dist, sc["speed_ms"], r)).astype("int64")
    lon, lat = lonlat(lx, ly)
    ps = ParticleSet(
        lon=lon, lat=lat,
        landed_at=np.full(n, t_find).astype("datetime64[s]"),
        launched_at=launched.astype("datetime64[s]"),
        launch_lon=lon, launch_lat=lat,
    )  # fmt: skip
    return SimulationResult.from_particles(
        ps, kind="backtrack", night=night, seed=seed, source="mock", synthetic=False
    )


def _night_midpoint(night: date | None) -> datetime:
    """23:00 local of `night` (default: the first demo night)."""
    from zoneinfo import ZoneInfo

    p = load_params()
    d = night or date.fromisoformat(p["demo_nights"][0]["night"])
    return datetime(d.year, d.month, d.day, 23, 0, tzinfo=ZoneInfo(p["timezone"]))


def demo_observation(sim: SimulationResult) -> dict:
    """A plausible synthetic radar contact for a forward mock run (used by examples/tests).

    Position of the median-landing particle at 80% of its flight.
    """
    p = sim.particles
    x, y = xy(p.lon, p.lat)
    mx, my = np.median(x), np.median(y)
    i = int(np.argmin(np.hypot(x - mx, y - my)))
    lx, ly = xy(p.launch_lon[i], p.launch_lat[i])
    f = 0.8
    ox, oy = lx + f * (x[i] - lx), ly + f * (y[i] - ly)
    t0, t1 = p.launched_at[i].astype("int64"), p.landed_at[i].astype("int64")
    t = datetime.fromtimestamp(int(t0 + f * (t1 - t0)), tz=ZoneInfo("UTC"))
    lon, lat = lonlat(ox, oy)
    return {"lat": round(float(lat), 5), "lon": round(float(lon), 5), "time": t.isoformat()}
