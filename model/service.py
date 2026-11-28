"""model entry points for the backend adapter: cached runs + a lightweight state handle."""

from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import date as _date
from typing import Any

from model import config as cfg
from model import filter as pf
from model import postprocess as pp
from model.simulate import (
    PARTIAL_WINDOW_LOCAL, SimResult, launch_window_utc, needs_partial_window, simulate_raw,
)
from model.wind import from_epoch, get_wind_field

CACHE_SIZE = 4  # full runs kept in memory (tracks dominate)
TRACKS_SAMPLE_K = 40
TRACKS_SAMPLE_STEP_S = 300


class NightUnavailable(Exception):
    """no cached wind for the requested night."""


@dataclass(frozen=True)
class RunKey:
    date: str
    n: int
    seed: int
    t_float_median_s: float
    t_float_sigma: float
    window_local: tuple[str, str] | None  # None = full configured window


@dataclass(frozen=True)
class PostKey:
    """prior run + the ordered radar contacts applied to it."""

    prior: RunKey
    obs: tuple[pf.Obs, ...]

    @property
    def filter_seed(self) -> int:
        return self.prior.seed * 1000 + len(self.obs)


Key = RunKey | PostKey


@dataclass
class ModelState:
    """attached to the backend's SimulationResult (not serialized).
    sim() returns the full SimResult (tracks included); recomputed deterministically if evicted."""

    key: Key
    partial: bool
    tracks_sample: list[dict] = field(repr=False)
    extra: dict = field(default_factory=dict, repr=False)  # params given to the backend

    def sim(self) -> SimResult:
        return run(self.key)

    @property
    def run_key(self) -> RunKey:
        return self.key.prior if isinstance(self.key, PostKey) else self.key

    @property
    def observations(self) -> tuple[pf.Obs, ...]:
        return self.key.obs if isinstance(self.key, PostKey) else ()


_CACHE: OrderedDict[Key, SimResult] = OrderedDict()
_LOCK = threading.Lock()


def _compute(key: Key) -> SimResult:
    if isinstance(key, PostKey):
        parent = key.prior if len(key.obs) == 1 else PostKey(key.prior, key.obs[:-1])
        return pf.assimilate(run(parent), key.obs[-1], seed=key.filter_seed)
    return simulate_raw(key.date, n=key.n, seed=key.seed, t_float_median_s=key.t_float_median_s,
                        t_float_sigma=key.t_float_sigma, launch_window_local=key.window_local)


def run(key: Key) -> SimResult:
    with _LOCK:
        hit = _CACHE.get(key)
        if hit is not None:
            _CACHE.move_to_end(key)
            return hit
    sim = _compute(key)
    with _LOCK:
        _CACHE[key] = sim
        while len(_CACHE) > CACHE_SIZE:
            _CACHE.popitem(last=False)
    return sim


def make_key(night: _date | str, n: int, seed: int, params: dict[str, Any] | None = None) -> RunKey:
    """validate wind coverage and build the run key; params may override t_float."""
    night_s = night.isoformat() if isinstance(night, _date) else str(night)
    params = params or {}
    wf = get_wind_field()
    w0, _ = launch_window_utc(night_s)
    _, p1 = launch_window_utc(night_s, PARTIAL_WINDOW_LOCAL)
    if wf.t_min > w0 or wf.t_max < p1:
        raise NightUnavailable(
            f"no wind data for night {night_s}: cached ERA5 covers "
            f"{from_epoch(wf.t_min)}..{from_epoch(wf.t_max)}"
        )
    window = PARTIAL_WINDOW_LOCAL if needs_partial_window(night_s, wf) else None
    return RunKey(
        date=night_s, n=int(n), seed=int(seed),
        t_float_median_s=float(params.get("t_float_median_s", cfg.T_FLOAT_MEDIAN_S)),
        t_float_sigma=float(params.get("t_float_sigma", cfg.T_FLOAT_SIGMA)),
        window_local=window,
    )


_OUT: OrderedDict[RunKey, tuple] = OrderedDict()  # contours/extra/state per run (small)


def _plan_extra(sim, cm: dict) -> dict:
    """core (50% hpd) area + the zone /plan should cut (see postprocess.plan_zone), json-ready."""
    from shapely.geometry import mapping

    pz = pp.plan_zone(sim, cm)
    return {"core50_km2": round(pp.area_km2(cm[0.5]), 2),
            "plan_zone": {**pz, "geometry": mapping(pz["geometry"])}}


def simulate(night: _date | str, n: int, seed: int, params: dict[str, Any] | None = None):
    """run (or reuse) a wind-conditioned simulation.
    returns (sim, contours_lonlat {0.5, 0.8, 0.95}, extra params dict, ModelState)."""
    key = make_key(night, n, seed, params)
    sim = run(key)
    with _LOCK:
        hit = _OUT.get(key)
    if hit is not None:
        return (sim, *hit)
    cm = pp.contours_metric(sim)
    contours = {lv: pp._as_area(pp.geom_to_lonlat(g)) for lv, g in cm.items()}
    extra = {
        **pp.launch_shares(sim),
        **_plan_extra(sim, cm),
        "partial": key.window_local is not None,
        "launch_window_local": list(key.window_local or (cfg.LAUNCH_LOCAL_START, cfg.LAUNCH_LOCAL_END)),
        "launch_centroid": pp.launch_centroid(sim),
        "t_float_median_s": key.t_float_median_s,
        "t_float_sigma": key.t_float_sigma,
        "n_launched": int(sim.meta["n_launched_total"]),
        "n_lt": int(sim.n),
        "shortfall": int(sim.meta["shortfall"]),
        "wind_range": [from_epoch(sim.params["wind_range"][0]), from_epoch(sim.params["wind_range"][1])],
    }
    state = ModelState(key=key, partial=extra["partial"],
                       tracks_sample=pp.tracks_sample(sim, TRACKS_SAMPLE_K, TRACKS_SAMPLE_STEP_S),
                       extra=extra)
    with _LOCK:
        _OUT[key] = (contours, extra, state)
        while len(_OUT) > 16:
            _OUT.popitem(last=False)
    return sim, contours, extra, state


_CARRY = ("partial", "launch_window_local", "launch_centroid", "t_float_median_s", "t_float_sigma",
          "wind_range", "viability", "share_in_lithuania_launched", "share_back_to_belarus",
          "share_outside_lithuania")


def assimilate(prior_state: ModelState, obs: pf.Obs):
    """apply one radar contact to a prior (or an earlier posterior).
    returns (posterior sim, contours_lonlat, extra params, new ModelState)."""
    key = PostKey(prior_state.run_key, prior_state.observations + (obs,))
    prior = prior_state.sim()
    post = run(key)
    cm_post = pp.contours_metric(post)
    contours = {lv: pp._as_area(pp.geom_to_lonlat(g)) for lv, g in cm_post.items()}
    m = post.meta
    extra = {
        **{k: prior_state.extra[k] for k in _CARRY if k in prior_state.extra},
        "ess": round(float(m["ess"]), 1),
        "sigma_used_km": round(float(m["sigma_used_km"]), 2),
        "n_observations": len(key.obs),
        "area80_prior": round(pp.area_km2(pp.contours_metric(prior)[0.8]), 2),
        "area80_posterior": round(pp.area_km2(cm_post[0.8]), 2),
        "synthetic_radar": any(o.synthetic for o in key.obs),
        "warning": m["warning"],
        "n_unique_parents": m["n_unique_parents"],
        "n_landed": int(post.landed.sum()),
        "status_counts": post.counts(),
        "airport_risk_landed": round(float(pp.crossed_airport(post)[post.landed].mean()), 4)
        if post.landed.any() else 0.0,
        "last_contact": bool(obs.last_contact),
        **_plan_extra(post, cm_post),
    }
    state = ModelState(key=key, partial=prior_state.partial,
                       tracks_sample=pp.tracks_sample(post, TRACKS_SAMPLE_K, TRACKS_SAMPLE_STEP_S),
                       extra=extra)
    return post, contours, extra, state


# --- back-trajectories ---

_BT: OrderedDict[tuple, object] = OrderedDict()


def backtrack(lon: float, lat: float, t_find: float | None, n: int, seed: int,
              night: str | None = None, land_window: tuple[float, float] | None = None):
    """cached model.backtrack.backtrack (small lru). t_find None: pass night + land_window."""
    from model.backtrack import backtrack as _bt

    key = (round(float(lon), 6), round(float(lat), 6), t_find, int(n), int(seed), night, land_window)
    with _LOCK:
        hit = _BT.get(key)
    if hit is not None:
        return hit
    res = _bt(lon, lat, t_find, n=n, seed=seed, night=night, land_window=land_window)
    with _LOCK:
        _BT[key] = res
        while len(_BT) > 4:
            _BT.popitem(last=False)
    return res
