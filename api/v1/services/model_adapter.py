"""ModelAdapter: the only door between the API and the trajectory model.

The ML model's output format is NOT decided yet. `SimulationResult` therefore accepts
either a particle set or ready-made contour polygons (or both); everything the API
returns (contours, heatmap, stats) is derived from whichever is present
(see api/v1/services/products.py).

Select with env MODEL_BACKEND=mock|real|cached (default mock). `cached` serves the precomputed
real-model demo scenario from demo_cache/ (no ERA5, little RAM): see CachedModelAdapter.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Protocol

import numpy as np
from shapely.geometry import MultiPolygon, Polygon, mapping, shape

from api.v1.schemas import Find, Observation
from api.v1.services import BackendNotAvailable

from api.v1.schemas.common import Source  # noqa: E402  (single provenance vocabulary)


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
    name: Literal["mock", "real", "cached"]

    def simulate(
        self, night: date, n_particles: int, seed: int, params: dict[str, Any]
    ) -> SimulationResult: ...

    def assimilate(self, prior: SimulationResult, observation: Observation) -> SimulationResult: ...

    def backtrack(self, find: Find, n_particles: int, seed: int) -> SimulationResult: ...

    def default_seed(self, endpoint: Literal["simulate", "backtrack"], *key) -> int: ...


def _params_seed(endpoint: str) -> int:
    """real/cached default seeds from params.yaml (the seeds behind the pitch numbers)."""
    from core.config import load_params

    return int(load_params()["balloon"]["default_seeds"][endpoint])


class NightNotAvailable(Exception):
    """No wind data / forecast for the requested night. Mapped to HTTP 404."""


class ModelNotAvailable(BackendNotAvailable):
    """The configured model backend cannot serve this call. Mapped to HTTP 501."""


class MockModelAdapter:
    name: Literal["mock"] = "mock"

    def default_seed(self, endpoint, *key):
        from api.v1.mocks.trajectories import default_seed

        return default_seed(*key)  # hashed from the request, as before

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

    def default_seed(self, endpoint, *key):
        return _params_seed(endpoint)

    def demo_observations(self, night: date) -> list[dict] | None:
        """demo radar contacts of the night (the same scenario the demo cache holds)."""
        sc = _scenario(night)
        return None if sc is None else _demo_obs(sc)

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
            kind="forward", night=night, seed=seed, n_particles=len(ps), source="era5_backtest",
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
            raise ModelNotAvailable(
                "prior was not produced by the real model; call /simulate first"
            )
        obs = Obs(
            lon=float(observation.lon), lat=float(observation.lat),
            t=float(observation.time.timestamp()),
            altitude_m=None if observation.altitude_m is None else float(observation.altitude_m),
            sigma_km=float(observation.sigma_km), synthetic=bool(observation.synthetic),
            last_contact=bool(getattr(observation, "last_contact", False)),
        )  # fmt: skip
        post, contours, extra, new_state = service.assimilate(state, obs)
        return SimulationResult(
            kind="forward", night=prior.night, seed=prior.seed, n_particles=prior.n_particles,
            source="era5_backtest", synthetic=prior.synthetic or obs.synthetic,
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
        t_find = None if find.time is None else find.time.timestamp()
        night = getattr(find, "night", None)
        try:
            if t_find is None:  # no find time: landings uniform over the incident night
                from model.backtrack import default_night, night_land_window

                night = night.isoformat() if night else default_night()
                if night is None:
                    raise FindOutsideWind("no night in the loaded ERA5 covers a find without a time")
                bt = service.backtrack(find.lon, find.lat, None, n, seed, night=night,
                                       land_window=night_land_window(night))
            else:
                bt = service.backtrack(find.lon, find.lat, t_find, n, seed)
        except FindOutsideWind as e:
            raise NightNotAvailable(str(e)) from e
        if bt.launch_lon.size == 0:
            raise ApiError(
                422,
                "no_launch_area",
                "no back-trajectory reaches the ground in Belarus",
                {"params": bt.params},
            )
        ps = ParticleSet(
            lon=bt.launch_lon, lat=bt.launch_lat, weight=bt.weight,
            landed_at=bt.landing_time.astype("int64").astype("datetime64[s]"),
            launched_at=bt.launch_time.astype("int64").astype("datetime64[s]"),
            launch_lon=bt.launch_lon, launch_lat=bt.launch_lat,
        )  # fmt: skip
        return SimulationResult(
            kind="backtrack", night=date.fromisoformat(bt.night), seed=seed, n_particles=n,
            source="era5_backtest", synthetic=False, particles=ps, contours=bt.contours_lonlat(),
            params={**bt.params, "n_requested": int(n_particles)}, model_state=bt,
        )  # fmt: skip


DEMO_CACHE_DIR = Path(
    os.environ.get("DEMO_CACHE_DIR", Path(__file__).resolve().parents[3] / "demo_cache")
)


CACHE_OBS_TOL_KM = 1.0  # a cached contact matches if within 1 km and 5 min of the request
CACHE_OBS_TOL_S = 300
CACHE_FIND_TOL_KM = 1.0
CACHE_FIND_TOL_S = 3600


class CachedModelAdapter:
    """Precomputed real-model demo (model/scripts/export_demo_cache.py), same schemas as `real`.

    demo_cache/<yyyymmdd>/ holds one scenario: /simulate for that night (any seed or n), the
    radar contacts in order (marks 1, 2 and last contact) and the backtrack from the demo find.
    Cache hits are served as source "demo_cached". A miss (another contact, another find) is
    computed live with the real model when ERA5 is on this server (source "era5_backtest"),
    replaying the cached contacts first so a chain stays consistent; without ERA5 a miss is a
    422 "not_in_demo_cache" that lists the demo inputs.
    """

    name: Literal["cached"] = "cached"

    def default_seed(self, endpoint, *key):
        return _params_seed(endpoint)

    def demo_observations(self, night: date) -> list[dict] | None:
        """the demo radar contacts of this night, in order (for /scenarios)."""
        sc = _scenario(night)
        return None if sc is None else _demo_obs(sc)

    def simulate(self, night, n_particles, seed, params):
        sc = _scenario(night)
        if sc is None:
            if _era5_available():
                return RealModelAdapter().simulate(night, n_particles, seed, params)
            raise NightNotAvailable(
                f"cached backend has no demo scenario for {night} "
                f"(available: {', '.join(_cached_nights()) or 'none'})"
            )
        res = _cached_result(sc, "simulate")
        res.params.update(n_requested=int(n_particles), requested_seed=int(seed))
        return res

    def assimilate(self, prior, observation):
        if prior.source == "era5_backtest":  # a live chain continues live
            return RealModelAdapter().assimilate(prior, observation)
        sc = _scenario(prior.night)
        step = (prior.params or {}).get("cache_step")
        if sc is not None and step is not None:
            name = f"assimilate_{int(step) + 1}"
            o = next((x["request"]["observation"] for x in sc["steps"] if x["name"] == name), None)
            if o is not None and _same_obs(observation, o):
                return _cached_result(sc, name)
        return self._live_assimilate(prior, observation, sc)

    def backtrack(self, find, n_particles, seed):
        night = getattr(find, "night", None) or (_night_of(find.time) if find.time else None)
        sc = _scenario(night) if night else None
        st = None if sc is None else next((x for x in sc["steps"] if x["name"] == "backtrack"), None)
        if st is not None and find.time is not None:
            f = st["request"]["find"]
            dt = abs(find.time.timestamp() - datetime.fromisoformat(f["time"]).timestamp())
            if _km(find.lon, find.lat, f["lon"], f["lat"]) <= CACHE_FIND_TOL_KM and dt <= CACHE_FIND_TOL_S:
                return _cached_result(sc, "backtrack")
        self._need_era5("find", {"demo_find": None if st is None else st["request"]["find"]})
        return RealModelAdapter().backtrack(find, n_particles, seed)

    def _live_assimilate(self, prior, observation, sc):
        """recompute the prior's chain with the real model, then apply the new contact."""
        self._need_era5("radar contact", {"demo_contacts": None if sc is None else _demo_obs(sc)})
        real = RealModelAdapter()
        cur = real.simulate(prior.night, prior.n_particles, prior.seed, {})
        for o in prior.params.get("observations", []):
            cur = real.assimilate(cur, Observation(**o))
        return real.assimilate(cur, observation)

    @staticmethod
    def _need_era5(what: str, details: dict) -> None:
        if _era5_available():
            return
        from api.v1.errors import ApiError

        raise ApiError(
            422, "not_in_demo_cache",
            f"this {what} is not in the precomputed demo and the server has no ERA5 to compute it; "
            "use the demo inputs listed in details (GET /scenarios has the demo contacts)",
            details,
        )  # fmt: skip


CACHE_OBS_TOL_KM = 1.0  # a request matches a cached contact within 1 km and 5 min
CACHE_OBS_TOL_S = 300
CACHE_FIND_TOL_KM = 1.0  # and a cached find within 1 km and 5 min
CACHE_FIND_TOL_S = 300


def _same_obs(obs, o: dict) -> bool:
    dt = abs(obs.time.timestamp() - datetime.fromisoformat(o["time"]).timestamp())
    return (
        _km(obs.lon, obs.lat, o["lon"], o["lat"]) <= CACHE_OBS_TOL_KM
        and dt <= CACHE_OBS_TOL_S
        and bool(getattr(obs, "last_contact", False)) == bool(o.get("last_contact", False))
    )


def _demo_obs(sc: dict) -> list[dict]:
    steps = sorted((x for x in sc["steps"] if x["name"].startswith("assimilate_")),
                   key=lambda x: int(x["name"].split("_")[1]))
    return [x["request"]["observation"] for x in steps]


@lru_cache(maxsize=1)
def _era5_available() -> bool:
    """true when the real model can run here (ERA5 files load)."""
    try:
        from model.wind import get_wind_field

        get_wind_field()
        return True
    except Exception:  # noqa: BLE001 - any failure means: no live model on this server
        return False


def _km(lon1, lat1, lon2, lat2) -> float:
    dx = (lon1 - lon2) * 111.32 * np.cos(np.radians((lat1 + lat2) / 2))
    return float(np.hypot(dx, (lat1 - lat2) * 111.32))


def _night_of(t: datetime) -> date:
    """evening date of the night containing t (local minus 12 h)."""
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    from core.config import load_params

    return (t.astimezone(ZoneInfo(load_params()["timezone"])) - timedelta(hours=12)).date()


def _cached_nights() -> list[str]:
    if not DEMO_CACHE_DIR.is_dir():
        return []
    return sorted(p.name for p in DEMO_CACHE_DIR.iterdir() if (p / "manifest.json").exists())


@lru_cache(maxsize=8)
def _scenario_by_key(key: str) -> dict | None:
    path = DEMO_CACHE_DIR / key / "manifest.json"
    return json.loads(path.read_text()) | {"_dir": str(path.parent)} if path.exists() else None


def _scenario(night: date) -> dict | None:
    return _scenario_by_key(night.strftime("%Y%m%d"))


@lru_cache(maxsize=16)
def _load_result_json(path: str) -> dict:
    return json.loads(Path(path).read_text())


def _cached_result(sc: dict, name: str) -> SimulationResult:
    st = next(s for s in sc["steps"] if s["name"] == name)
    res = result_from_json(_load_result_json(str(Path(sc["_dir"]) / st["result"])))
    step = (
        0
        if name == "simulate"
        else int(name.split("_")[1])
        if name.startswith("assimilate_")
        else None
    )
    obs = _demo_obs(sc)[: step or 0] if step is not None else []
    res.source = "demo_cached"
    res.params.update(cached=True, cache_step=step, observations=obs)
    return res


def result_to_json(res: SimulationResult) -> dict:
    """adapter result -> json (full float precision, so cached responses equal the real ones)."""
    ps = res.particles

    def arr(a, kind=float):
        if a is None:
            return None
        if np.issubdtype(np.asarray(a).dtype, np.datetime64):
            return np.asarray(a).astype("datetime64[s]").astype("int64").tolist()
        return np.asarray(a).astype(kind).tolist()

    return {
        "kind": res.kind, "night": res.night.isoformat(), "seed": res.seed, "n_particles": res.n_particles,
        "source": res.source, "synthetic": res.synthetic,
        "particles": None if ps is None else {
            "lon": arr(ps.lon), "lat": arr(ps.lat), "weight": arr(ps.weight),
            "landed_at": arr(ps.landed_at), "launched_at": arr(ps.launched_at),
            "launch_lon": arr(ps.launch_lon), "launch_lat": arr(ps.launch_lat),
            "crossed_airport": arr(ps.crossed_airport, bool),
        },
        "contours": None if not res.contours else {str(k): mapping(g) for k, g in res.contours.items()},
        "params": json.loads(json.dumps(res.params, default=_json_default)),
    }  # fmt: skip


def _json_default(o):
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (datetime, date)):
        return o.isoformat()
    return str(o)


def result_from_json(d: dict) -> SimulationResult:
    p = d.get("particles")
    ps = None
    if p is not None:

        def ts(a):
            return None if a is None else np.asarray(a, "int64").astype("datetime64[s]")

        def fl(a):
            return None if a is None else np.asarray(a, float)

        ps = ParticleSet(
            lon=fl(p["lon"]), lat=fl(p["lat"]), weight=fl(p["weight"]),
            landed_at=ts(p["landed_at"]), launched_at=ts(p["launched_at"]),
            launch_lon=fl(p["launch_lon"]), launch_lat=fl(p["launch_lat"]),
            crossed_airport=None if p["crossed_airport"] is None else np.asarray(p["crossed_airport"], bool),
        )  # fmt: skip
    contours = (
        None if not d.get("contours") else {float(k): shape(g) for k, g in d["contours"].items()}
    )
    return SimulationResult(
        kind=d["kind"], night=date.fromisoformat(d["night"]), seed=d["seed"], n_particles=d["n_particles"],
        source=d["source"], synthetic=d["synthetic"], particles=ps, contours=contours,
        params=dict(d.get("params") or {}),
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
            from core.config import load_params

            night = date.fromisoformat(load_params()["demo_nights"][0]["night"])
            ad = RealModelAdapter()
            ad.simulate(night, 0, ad.default_seed("simulate", night.isoformat()), {})
            log.info("real model warm-up done for %s", night)
        except Exception:
            log.exception("real model warm-up failed")

    threading.Thread(target=work, name="model-warm-up", daemon=True).start()


def model_backend() -> str:
    return os.environ.get("MODEL_BACKEND", "mock")


BACKEND_SOURCE: dict[str, Source] = {"mock": "mock", "real": "era5_backtest", "cached": "demo_cached"}


def backend_source(name: str | None = None) -> Source:
    """meta.source of trajectory results from a model backend (default: the configured one)."""
    return BACKEND_SOURCE.get(name or model_backend(), "mock")


@lru_cache(maxsize=3)
def _adapter(name: str) -> ModelAdapter:
    if name == "mock":
        return MockModelAdapter()
    if name == "real":
        return RealModelAdapter()
    if name == "cached":
        return CachedModelAdapter()
    raise BackendNotAvailable(f"unknown MODEL_BACKEND={name!r} (expected mock|real|cached)")


def get_model_adapter() -> ModelAdapter:
    return _adapter(model_backend())


def to_datetime64(t: datetime) -> np.datetime64:
    """Aware datetime -> numpy datetime64[s] in UTC."""
    return np.datetime64(int(t.timestamp()), "s")
