"""ModelAdapter: the only door between the API and the trajectory model.

The ML model's output format is NOT decided yet. `SimulationResult` therefore accepts
either a particle set or ready-made contour polygons (or both); everything the API
returns (contours, heatmap, stats) is derived from whichever is present
(see api/v1/services/products.py).

Select with env MODEL_BACKEND=mock|real (default mock).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import lru_cache
from typing import Any, Literal, Protocol

import numpy as np
from shapely.geometry import MultiPolygon, Polygon

from api.v1.schemas import Find, Observation
from api.v1.services import BackendNotAvailable

Source = Literal["mock", "model"]


@dataclass
class ParticleSet:
    """End states of an ensemble. Arrays have equal length N; lon/lat in EPSG:4326.

    For a forward run, lon/lat are landing points; for a backtrack run, launch points.
    """

    lon: np.ndarray
    lat: np.ndarray
    weight: np.ndarray | None = None  # normalised to sum 1 in __post_init__
    landed_at: np.ndarray | None = None  # datetime64[s], UTC
    launched_at: np.ndarray | None = None  # datetime64[s], UTC
    launch_lon: np.ndarray | None = None
    launch_lat: np.ndarray | None = None
    crossed_airport: np.ndarray | None = None  # bool; None -> stats fall back to landings

    def __post_init__(self):
        self.lon = np.asarray(self.lon, float)
        self.lat = np.asarray(self.lat, float)
        w = np.ones(self.lon.size) if self.weight is None else np.asarray(self.weight, float)
        self.weight = w / w.sum()

    def __len__(self) -> int:
        return int(self.lon.size)

    @property
    def flight_duration_min(self) -> np.ndarray | None:
        if self.landed_at is None or self.launched_at is None:
            return None
        return (self.landed_at - self.launched_at).astype("timedelta64[s]").astype(float) / 60.0

    def take(self, idx: np.ndarray) -> ParticleSet:
        def sel(a):
            return None if a is None else a[idx]

        return ParticleSet(
            lon=self.lon[idx], lat=self.lat[idx], weight=self.weight[idx],
            landed_at=sel(self.landed_at), launched_at=sel(self.launched_at),
            launch_lon=sel(self.launch_lon), launch_lat=sel(self.launch_lat),
            crossed_airport=sel(self.crossed_airport),
        )  # fmt: skip


Contours = dict[float, Polygon | MultiPolygon]  # level -> lon/lat geometry


@dataclass
class SimulationResult:
    kind: Literal["forward", "backtrack"]
    night: date
    seed: int
    n_particles: int
    source: Source
    synthetic: bool
    particles: ParticleSet | None = None
    contours: Contours | None = None
    params: dict[str, Any] = field(default_factory=dict)
    # in-process handle from the real model (full trajectories for assimilation); never serialized
    model_state: Any = field(default=None, repr=False, compare=False)

    def __post_init__(self):
        if self.particles is None and not self.contours:
            raise ValueError("SimulationResult needs particles or contours")

    @classmethod
    def from_particles(cls, particles: ParticleSet, **kw) -> SimulationResult:
        return cls(particles=particles, n_particles=kw.pop("n_particles", len(particles)), **kw)

    @classmethod
    def from_contours(cls, contours: Contours, **kw) -> SimulationResult:
        """Contours are lon/lat polygons keyed by mass level (0.5, 0.8, 0.95)."""
        return cls(contours=dict(contours), n_particles=kw.pop("n_particles", 0), **kw)


class ModelAdapter(Protocol):
    name: Literal["mock", "real"]

    def simulate(
        self, night: date, n_particles: int, seed: int, params: dict[str, Any]
    ) -> SimulationResult: ...

    def assimilate(self, prior: SimulationResult, observation: Observation) -> SimulationResult: ...

    def backtrack(self, find: Find, n_particles: int, seed: int) -> SimulationResult: ...


class NightNotAvailable(Exception):
    """No wind data / forecast for the requested night. Mapped to HTTP 404."""


class ModelNotAvailable(BackendNotAvailable):
    """The configured model backend cannot serve this call. Mapped to HTTP 501."""


class MockModelAdapter:
    name: Literal["mock"] = "mock"

    def simulate(self, night, n_particles, seed, params):
        from api.v1.mocks import trajectories

        return trajectories.simulate(night, n_particles, seed, params)

    def assimilate(self, prior, observation):
        from api.v1.mocks import trajectories

        return trajectories.assimilate(prior, observation)

    def backtrack(self, find, n_particles, seed):
        from api.v1.mocks import trajectories

        return trajectories.backtrack(find, n_particles, seed)


class RealModelAdapter:
    """ERA5 Monte Carlo model (model/ package).

    simulate: wind-conditioned ensemble, every particle lands in Lithuania (n_particles of them).
    The result carries particles AND the model's own contours {0.5, 0.8, 0.95}; extra keys in
    `params` (not serialized by the API yet):
      share_in_lithuania_launched, share_back_to_belarus, share_outside_lithuania, viability
        -> shares over ALL launched balloons (stats() shares are over the LT-conditioned set)
      partial, launch_window_local, launch_centroid [lon, lat], t_float_median_s, t_float_sigma,
      n_launched, n_lt, shortfall, wind_range
    `model_state` holds full trajectories (model.service.ModelState: .sim(), .tracks_sample).
    """

    name: Literal["real"] = "real"

    def simulate(self, night, n_particles, seed, params):
        from model import config as mcfg
        from model import service

        n = max(int(n_particles), mcfg.N_DEFAULT)  # the filter needs a dense prior
        try:
            sim, contours, extra, state = service.simulate(night, n, seed, params)
        except service.NightUnavailable as e:
            raise NightNotAvailable(str(e)) from e
        ps = _particles_from_sim(sim)
        return SimulationResult(
            kind="forward", night=night, seed=seed, n_particles=len(ps), source="model",
            synthetic=False, particles=ps, contours=contours,
            params={**dict(params or {}), **extra, "n_requested": int(n_particles)},
            model_state=state,
        )  # fmt: skip

    def assimilate(self, prior, observation):
        """Particle filter on the prior's trajectories; works on a posterior too (chaining).

        Extra `params`: ess, sigma_used_km, n_observations, area80_prior, area80_posterior,
        synthetic_radar, warning (set when the contact is outside the particle cloud and the
        radar sigma was widened), n_landed, status_counts, airport_risk_landed.
        """
        from model import service
        from model.filter import Obs

        state = getattr(prior, "model_state", None)
        if state is None:
            raise ModelNotAvailable("prior was not produced by the real model; call /simulate first")
        obs = Obs(
            lon=float(observation.lon), lat=float(observation.lat),
            t=float(observation.time.timestamp()),
            altitude_m=None if observation.altitude_m is None else float(observation.altitude_m),
            sigma_km=float(observation.sigma_km), synthetic=bool(observation.synthetic),
        )  # fmt: skip
        post, contours, extra, new_state = service.assimilate(state, obs)
        return SimulationResult(
            kind="forward", night=prior.night, seed=prior.seed, n_particles=prior.n_particles,
            source="model", synthetic=prior.synthetic or obs.synthetic,
            particles=_particles_from_sim(post), contours=contours,
            params={**prior.params, **extra}, model_state=new_state,
        )  # fmt: skip

    def backtrack(self, find, n_particles, seed):
        """Reverse trajectories from the find; particles = launch points inside Belarus,
        weight = soft launch-time prior; contours = the model's launch-density zones.

        Extra `params`: share_in_belarus_all (before keeping Belarus launches), n_launch_in_by,
        reverse_status_counts, launch_centroid, area80_km2, area_km2, centroid_to_border_km,
        nearest_by_town, flight_h_median, landing_window, partial_wind, warning.
        `model_state` = model.backtrack.BacktrackResult (tracks_sample: 40 reverse tracks).
        """
        from api.v1.errors import ApiError
        from model import config as mcfg
        from model import service
        from model.backtrack import FindOutsideWind

        n = max(int(n_particles), mcfg.N_DEFAULT)
        try:
            bt = service.backtrack(find.lon, find.lat, find.time.timestamp(), n, seed)
        except FindOutsideWind as e:
            raise NightNotAvailable(str(e)) from e
        if bt.launch_lon.size == 0:
            raise ApiError(422, "no_launch_area", "no back-trajectory reaches the ground in Belarus",
                           {"params": bt.params})
        ps = ParticleSet(
            lon=bt.launch_lon, lat=bt.launch_lat, weight=bt.weight,
            landed_at=bt.landing_time.astype("int64").astype("datetime64[s]"),
            launched_at=bt.launch_time.astype("int64").astype("datetime64[s]"),
            launch_lon=bt.launch_lon, launch_lat=bt.launch_lat,
        )  # fmt: skip
        return SimulationResult(
            kind="backtrack", night=date.fromisoformat(bt.night), seed=seed, n_particles=n,
            source="model", synthetic=False, particles=ps, contours=bt.contours_lonlat(),
            params={**bt.params, "n_requested": int(n_particles)}, model_state=bt,
        )  # fmt: skip


def _particles_from_sim(sim) -> ParticleSet:
    """landed particles of a model SimResult -> ParticleSet (lon/lat = landing points)."""
    from model.postprocess import crossed_airport

    m = sim.landed
    return ParticleSet(
        lon=sim.end_lon[m], lat=sim.end_lat[m],
        landed_at=sim.end_time[m].astype("int64").astype("datetime64[s]"),
        launched_at=sim.launch_time[m].astype("int64").astype("datetime64[s]"),
        launch_lon=sim.launch_lon[m], launch_lat=sim.launch_lat[m],
        crossed_airport=crossed_airport(sim)[m],
    )  # fmt: skip


def warm_up_real_model() -> None:
    """precompute the main demo night (default request) so the first /simulate is instant.
    runs in a background thread at api startup when MODEL_BACKEND=real; errors are logged only."""
    import logging
    import threading

    def work():
        log = logging.getLogger("driftwatch.model")
        try:
            from api.v1.mocks.trajectories import default_seed
            from core.config import load_params

            night = date.fromisoformat(load_params()["demo_nights"][0]["night"])
            RealModelAdapter().simulate(night, 0, default_seed(night.isoformat()), {})
            log.info("real model warm-up done for %s", night)
        except Exception:  # noqa: BLE001
            log.exception("real model warm-up failed")

    threading.Thread(target=work, name="model-warm-up", daemon=True).start()


def model_backend() -> str:
    return os.environ.get("MODEL_BACKEND", "mock")


@lru_cache(maxsize=2)
def _adapter(name: str) -> ModelAdapter:
    if name == "mock":
        return MockModelAdapter()
    if name == "real":
        return RealModelAdapter()
    raise BackendNotAvailable(f"unknown MODEL_BACKEND={name!r} (expected mock|real)")


def get_model_adapter() -> ModelAdapter:
    return _adapter(model_backend())


def to_datetime64(t: datetime) -> np.datetime64:
    """Aware datetime -> numpy datetime64[s] in UTC."""
    return np.datetime64(int(t.timestamp()), "s")
