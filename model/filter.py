"""particle filter: weight prior trajectories by a radar contact, resample, re-integrate."""

from __future__ import annotations

import time as _time
from dataclasses import dataclass

import numpy as np
from scipy.special import ndtr, ndtri

from model import config as cfg
from model.simulate import (
    ACTIVE, ASCENT, DESCENT, DONE, FLOAT, PENDING, SimResult, State, _airport_km, integrate, noise_coeffs,
)
from model.wind import get_wind_field

SIGMA_Z_M = 500.0
JITTER_H_M = 300.0
JITTER_Z_M = 100.0
MIN_ESS = 10.0
OUTSIDE_SIGMAS = 3.0  # widen if the nearest airborne particle is farther than this
MAX_WIDEN = 3  # sigma doublings
M_PER_DEG_LAT = 111320.0


@dataclass(frozen=True)
class Obs:
    """one radar contact; hashable so it can be part of a cache key."""

    lon: float
    lat: float
    t: float  # unix s
    altitude_m: float | None = None
    sigma_km: float = 1.5
    synthetic: bool = True
    # radar lost the target here because it started descending (h fell below its float altitude);
    # the filter then keeps only particles consistent with "descending from now on"
    last_contact: bool = False


def _xy_m(lon, lat, lon0, lat0):
    """local tangent-plane metres around (lon0, lat0); <0.1 % error within ~50 km."""
    x = (np.asarray(lon) - lon0) * np.cos(np.radians(lat0)) * M_PER_DEG_LAT
    y = (np.asarray(lat) - lat0) * M_PER_DEG_LAT
    return x, y


def positions_at(sim: SimResult, t: float) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """lon, lat, h at time t (linear between grid steps) and an airborne mask."""
    times = sim.times
    airborne = (sim.launch_time <= t) & (t < sim.end_time)
    k1 = int(np.clip(np.searchsorted(times, t, side="right"), 1, times.size - 1))
    k0 = k1 - 1
    f = float(np.clip((t - times[k0]) / (times[k1] - times[k0]), 0.0, 1.0))
    p = (1 - f) * sim.tracks[:, k0].astype(float) + f * sim.tracks[:, k1].astype(float)
    airborne &= np.isfinite(p).all(axis=1)
    return p[:, 0], p[:, 1], p[:, 2], airborne


def weights(sim: SimResult, obs: Obs) -> tuple[np.ndarray, float, float, str | None]:
    """normalised weights, ess, sigma used (km), warning. never raises."""
    lon, lat, h, air = positions_at(sim, obs.t)
    x, y = _xy_m(lon, lat, obs.lon, obs.lat)
    d2 = np.where(air, x**2 + y**2, np.inf)
    if obs.last_contact:  # an ascending balloon would stay in radar view: inconsistent
        k = int(np.clip(np.searchsorted(sim.times, obs.t, side="right"), 1, sim.times.size))
        with np.errstate(invalid="ignore"):
            top = np.nanmax(np.where(np.isfinite(sim.tracks[:, :k, 2]), sim.tracks[:, :k, 2], -np.inf), axis=1)
        d2 = np.where(top >= sim.h_float - 0.5, d2, np.inf)
    dz2 = (h - obs.altitude_m) ** 2 if obs.altitude_m is not None else np.zeros_like(d2)
    sig = obs.sigma_km * 1000.0
    d_near = float(np.sqrt(np.min(d2))) if np.isfinite(d2).any() else np.inf
    reason = None
    for widen in range(MAX_WIDEN + 1):
        logw = -d2 / (2 * sig**2)
        if obs.altitude_m is not None:
            logw = logw - dz2 / (2 * SIGMA_Z_M**2)
        if not np.isfinite(logw).any():  # nobody airborne at t
            return np.full(sim.n, 1.0 / sim.n), float(sim.n), sig / 1000, \
                "no prior particle airborne at the radar time; observation ignored"
        top = np.nanmax(logw[np.isfinite(logw)])
        w = np.where(np.isfinite(logw), np.exp(logw - top), 0.0)
        w /= w.sum()
        ess = 1.0 / float(np.sum(w**2))
        outside = d_near > OUTSIDE_SIGMAS * sig
        if not (outside or ess < MIN_ESS) or widen == MAX_WIDEN:
            break
        if reason is None:  # first trigger decides the message
            reason = "outside" if outside else "ess"
        sig *= 2.0
    warning = None
    if reason == "outside":
        warning = (f"radar mark outside particle cloud (nearest particle {d_near / 1000:.1f} km), "
                   f"sigma widened to {sig / 1000:.1f} km")
    elif reason == "ess":
        warning = (f"few particles near the radar mark (ESS below {MIN_ESS:.0f}), "
                   f"sigma widened to {sig / 1000:.1f} km")
    return w, ess, sig / 1000.0, warning


def systematic_resample(w: np.ndarray, n: int, rng: np.random.Generator) -> np.ndarray:
    u = (rng.random() + np.arange(n)) / n
    return np.minimum(np.searchsorted(np.cumsum(w), u), w.size - 1)


def _full_grid(sim: SimResult) -> np.ndarray:
    p = sim.params
    return p["grid_start"] + float(p["dt_s"]) * np.arange(int(p["grid_steps"]))


def _state_at(sim: SimResult, idx: np.ndarray, k: int, times: np.ndarray) -> State:
    """rebuild integrator state of particles idx at stored track entry k (times = stored times).
    with track stride > 1 the float start is known to one stored step (rejuvenation redraws it)."""
    t = times[k]
    tr = sim.tracks[idx]
    lon, lat, h = (tr[:, k, j].astype(float) for j in range(3))
    h_float = sim.h_float[idx]
    # first recorded step at float altitude -> float_end (see integrate: top at step k -> k+1)
    at_top = np.abs(tr[:, : k + 1, 2] - h_float[:, None].astype(np.float32)) < 0.5
    reached = at_top.any(axis=1)
    k_top = np.where(reached, at_top.argmax(axis=1), 0)
    float_end = np.where(reached, times[k_top] + sim.t_float[idx], np.inf)
    phase = np.where(~reached, ASCENT, np.where(t >= float_end, DESCENT, FLOAT)).astype(np.int8)
    pending = sim.launch_time[idx] > t  # only reachable via the uniform fallback
    phase[pending] = PENDING
    lon[pending], lat[pending], h[pending] = sim.launch_lon[idx][pending], sim.launch_lat[idx][pending], 0.0
    status = np.full(idx.size, ACTIVE, dtype=np.int8)
    end_time = np.full(idx.size, np.nan)
    done = ~(sim.end_time[idx] > t)  # stopped before this step: keep the parent's outcome
    phase[done] = DONE
    status[done] = sim.status[idx][done]
    end_time[done] = sim.end_time[idx][done]
    return State(
        lon=lon, lat=lat, h=h, phase=phase, status=status, launch_time=sim.launch_time[idx].copy(),
        float_end=float_end, end_time=end_time, w_up=sim.w_up[idx].copy(), h_float=h_float.copy(),
        t_float=sim.t_float[idx].copy(), w_down=sim.w_down[idx].copy(),
        nu=np.zeros(idx.size), nv=np.zeros(idx.size), min_airport_km=np.full(idx.size, np.inf),
    )  # fmt: skip


def rejuvenate(st: State, t: float, med: float, sig: float, rng: np.random.Generator) -> None:
    """redraw parameters the radar cannot observe from their prior, conditioned on the past:
    float duration (lognormal, > time already floated), descent rate, and the float altitude of
    particles still ascending. without this the resampled copies share their parents' future
    and the posterior zone is overconfident."""
    asc = np.flatnonzero(st.phase == ASCENT)
    flo = np.flatnonzero(st.phase == FLOAT)
    upcoming = np.r_[asc, flo]
    if upcoming.size == 0:
        return
    st.w_down[upcoming] = rng.uniform(cfg.W_DOWN_MIN, cfg.W_DOWN_MAX, upcoming.size)
    lo = np.maximum(st.h[asc], cfg.H_FLOAT_MIN)
    st.h_float[asc] = rng.uniform(np.minimum(lo, cfg.H_FLOAT_MAX), cfg.H_FLOAT_MAX)
    if med <= 0:
        return
    t_top = st.float_end[flo] - st.t_float[flo]
    elapsed = np.zeros(upcoming.size)
    elapsed[asc.size:] = np.maximum(t - t_top, 0.0)
    # truncated lognormal: z ~ N(0, 1) | med * exp(sig * z) > elapsed
    with np.errstate(divide="ignore"):
        a = np.where(elapsed > 0, np.log(elapsed / med) / sig, -np.inf)
    u = rng.uniform(ndtr(a), 1.0)
    t_new = med * np.exp(sig * ndtri(np.clip(u, 1e-12, 1 - 1e-12)))
    st.t_float[upcoming] = t_new
    st.float_end[flo] = t_top + t_new[asc.size:]


def assimilate(prior: SimResult, obs: Obs, seed: int) -> SimResult:
    """posterior SimResult (n = prior.n particles, not lt-conditioned) + filter stats in meta."""
    t_start = _time.perf_counter()
    wf = get_wind_field()
    rng = np.random.default_rng(seed)
    n = prior.n
    times = _full_grid(prior)
    stride = int(prior.params.get("track_stride", 1))
    rec = times[::stride]  # stored-track time axis
    if not times[0] <= obs.t <= times[-1]:
        raise ValueError("observation time outside simulation grid")  # router checks the night first

    w, ess, sig_km, warning = weights(prior, obs)
    idx = systematic_resample(w, n, rng)
    k = int(np.searchsorted(rec, obs.t, side="left"))  # first stored step at/after the contact
    k = min(k, prior.tracks.shape[1] - 1)
    st = _state_at(prior, idx, k, rec)

    # jitter airborne particles, fresh stationary wind noise
    air = (st.phase != DONE) & (st.phase != PENDING)
    m = int(air.sum())
    st.lat[air] += rng.normal(0, JITTER_H_M, m) / M_PER_DEG_LAT
    st.lon[air] += rng.normal(0, JITTER_H_M, m) / (M_PER_DEG_LAT * np.cos(np.radians(st.lat[air])))
    st.h[air] = np.maximum(st.h[air] + rng.normal(0, JITTER_Z_M, m), 1.0)
    st.nu[air] = rng.normal(0, cfg.WIND_NOISE_STD, m)
    st.nv[air] = rng.normal(0, cfg.WIND_NOISE_STD, m)
    rejuvenate(st, float(rec[k]), float(prior.params["t_float_median_s"]),
               float(prior.params["t_float_sigma"]), rng)
    if obs.last_contact:  # floaters start descending now (the radar saw the target go down)
        flo = st.phase == FLOAT
        st.phase[flo] = DESCENT
        st.float_end[flo] = float(rec[k])

    # tracks: past copied from the parent, future re-integrated
    tracks = np.full((n, rec.size, 3), np.nan, dtype=np.float32)
    kp = min(k, prior.tracks.shape[1])
    tracks[:, :kp] = prior.tracks[idx, :kp]
    past = prior.tracks[idx, :kp].astype(float)
    with np.errstate(invalid="ignore"):
        past_min = np.nanmin(np.where(np.isnan(past[..., 0]), np.inf,
                                      _airport_km(past[..., 0], past[..., 1])), axis=1)
    used = max(integrate(wf, st, times, k * stride, rng, tracks, stride), kp + 1)  # stopped stay frozen

    post = SimResult(
        date=prior.date, n=n, seed=seed, params={**prior.params}, times=rec[:used],
        tracks=tracks[:, :used], launch_lon=prior.launch_lon[idx], launch_lat=prior.launch_lat[idx],
        launch_time=st.launch_time, end_lon=st.lon, end_lat=st.lat, end_time=st.end_time,
        status=st.status, w_up=st.w_up, h_float=st.h_float, t_float=st.t_float, w_down=st.w_down,
        min_airport_km=np.minimum(past_min, st.min_airport_km),
        runtime_s=_time.perf_counter() - t_start,
        meta=dict(prior.meta, all_status=st.status, ess=ess, sigma_used_km=sig_km, warning=warning,
                  n_unique_parents=int(np.unique(idx).size), parent_index=idx,
                  observation=obs, conditioned=False),
    )  # fmt: skip
    return post
