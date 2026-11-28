"""model entry points for the backend adapter: cached runs + a lightweight state handle."""

from __future__ import annotations

import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import date as _date
from typing import Any

from model import config as cfg
from model import postprocess as pp
from model.simulate import (
    PARTIAL_WINDOW_LOCAL, SimResult, launch_window_utc, needs_partial_window, simulate_raw,
)
from model.wind import from_epoch, get_wind_field

CACHE_SIZE = 8  # full runs kept in memory (~10-30 MB each with tracks)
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


@dataclass
class ModelState:
    """attached to the backend's SimulationResult (not serialized).
    sim() returns the full SimResult (tracks included); recomputed deterministically if evicted."""

    key: RunKey
    partial: bool
    tracks_sample: list[dict] = field(repr=False)

    def sim(self) -> SimResult:
        return run(self.key)


_CACHE: OrderedDict[RunKey, SimResult] = OrderedDict()
_LOCK = threading.Lock()


def run(key: RunKey) -> SimResult:
    with _LOCK:
        hit = _CACHE.get(key)
        if hit is not None:
            _CACHE.move_to_end(key)
            return hit
    sim = simulate_raw(key.date, n=key.n, seed=key.seed, t_float_median_s=key.t_float_median_s,
                       t_float_sigma=key.t_float_sigma, launch_window_local=key.window_local)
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


def simulate(night: _date | str, n: int, seed: int, params: dict[str, Any] | None = None):
    """run (or reuse) a wind-conditioned simulation.
    returns (sim, contours_lonlat {0.5, 0.8, 0.95}, extra params dict, ModelState)."""
    key = make_key(night, n, seed, params)
    sim = run(key)
    contours = pp.contours_lonlat(sim)
    extra = {
        **pp.launch_shares(sim),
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
                       tracks_sample=pp.tracks_sample(sim, TRACKS_SAMPLE_K, TRACKS_SAMPLE_STEP_S))
    return sim, contours, extra, state
