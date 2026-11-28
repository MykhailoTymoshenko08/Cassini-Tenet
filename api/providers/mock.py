"""Deterministic synthetic data that honours the contract. NOT a forecast.

Same night -> same output, so the frontend can develop against stable data.
Every response carries meta.source = "mock".
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

import numpy as np
from scipy.optimize import linear_sum_assignment

from api import schemas as s
from api.providers.base import NightNotAvailable, Provider
from core.config import load_params
from core.grid.cells import Grid, cell_polygons, make_grid, to_lonlat, to_metric, top_mass_cells
from core.routing.coverage import DETOUR, coverage, greedy_positions, travel_min

EARLIEST = date(2023, 1, 1)
FORECAST_DAYS = 7
# Rough drone hotspot anchors near the LT-BY border (lat, lon). Synthetic.
DRONE_ANCHORS = [(54.27, 25.45), (54.05, 24.60), (54.00, 24.05), (55.15, 26.35), (54.60, 25.65)]


def _rng(*key) -> np.random.Generator:
    h = hashlib.sha256("|".join(map(str, key)).encode()).digest()
    return np.random.default_rng(int.from_bytes(h[:8], "little"))


def _tz() -> ZoneInfo:
    return ZoneInfo(load_params()["timezone"])


def _window(night: date) -> s.TimeWindow:
    tz = _tz()
    return s.TimeWindow(
        start=datetime.combine(night, time(18), tz),
        end=datetime.combine(night + timedelta(days=1), time(8), tz),
    )


def _meta(wind: s.WindSource = "ERA5") -> s.Meta:
    return s.Meta(source="mock", generated_at=datetime.now(UTC), wind_source=wind)


def _check_night(night: date) -> None:
    if not EARLIEST <= night <= date.today() + timedelta(days=FORECAST_DAYS):
        raise NightNotAvailable(f"no data for night {night}")


def _wind_source(night: date) -> s.WindSource:
    return "ECMWF-ENS" if night >= date.today() - timedelta(days=5) else "ERA5"


def _gauss_mix(x, y, centers_xy, sigmas_m, weights) -> tuple[np.ndarray, np.ndarray]:
    """Density and per-component responsibilities at metric points."""
    comps = np.stack(
        [
            w * np.exp(-((x - cx) ** 2 + (y - cy) ** 2) / (2 * sg**2))
            for (cx, cy), sg, w in zip(centers_xy, sigmas_m, weights)
        ]
    )
    dens = comps.sum(axis=0)
    resp = comps / np.maximum(dens, 1e-300)
    return dens, resp


@dataclass
class _Field:
    """Internal probability field on a metric grid."""

    grid: Grid
    p: np.ndarray  # (ny, nx), sums to 1
    eta: np.ndarray  # (ny, nx), unix seconds


def _risk(night: date) -> float:
    return float(np.round(_rng("risk", night).beta(2, 2.5) * 100, 1))


@lru_cache(maxsize=64)
def _balloon_field(night: date) -> _Field:
    rng = _rng("balloon", night)
    grid = make_grid(load_params()["grid"]["balloon_cell_km"] * 1000)
    x, y = grid.centers()
    k = int(rng.integers(2, 4))
    lat = rng.uniform(54.2, 55.4, k)
    lon = rng.uniform(24.0, 26.2, k)
    cxy = list(zip(*to_metric(lon, lat)))
    sig = rng.uniform(8_000, 25_000, k)
    w = rng.dirichlet(np.ones(k))
    dens, resp = _gauss_mix(x, y, cxy, sig, w)
    start = _window(night).start.timestamp()
    eta_k = start + rng.uniform(3, 9, k) * 3600
    eta = np.tensordot(eta_k, resp, axes=1)
    return _Field(grid, dens / dens.sum(), eta)


def _condition(f: _Field, obs: s.ObservationIn) -> _Field:
    ox, oy = to_metric(obs.lon, obs.lat)
    x, y = f.grid.centers()
    sigma = max(obs.radius_km * 2, 15) * 1000
    p = f.p * np.exp(-((x - ox) ** 2 + (y - oy) ** 2) / (2 * sigma**2))
    if p.sum() <= 0:
        p = f.p
    return _Field(f.grid, p / p.sum(), f.eta)


def _cells_fc(grid: Grid, p: np.ndarray, max_cells: int, props) -> s.FeatureCollection:
    idx = top_mass_cells(p, 0.99, max_cells)
    polys = cell_polygons(grid, idx)
    flat = p.ravel()
    return s.FeatureCollection(
        features=[
            s.Feature(
                id=int(i), geometry=s.Polygon(coordinates=ring), properties=props(int(i), flat[i])
            )
            for i, ring in zip(idx, polys)
        ]
    )


def _stations() -> list[dict]:
    return load_params()["interception"]["stations"]


class MockProvider(Provider):
    name = "mock"

    # --- nights -----------------------------------------------------------------
    def nights(self, start: date, end: date) -> s.NightList:
        demo = {date.fromisoformat(d) for d in load_params()["demo_nights"]}
        out = []
        d = start
        while d <= end:
            if EARLIEST <= d <= date.today() + timedelta(days=FORECAST_DAYS):
                r = _rng("night", d)
                out.append(
                    s.NightSummary(
                        night=d,
                        balloon_risk=_risk(d),
                        drone_risk=float(np.round(r.uniform(0, 100), 1)),
                        wind_from_by=bool(_risk(d) > 40),
                        is_demo=d in demo,
                    )
                )
            d += timedelta(days=1)
        return s.NightList(nights=out, meta=_meta("none"))

    # --- forecast ---------------------------------------------------------------
    def _forecast_from(self, night, f: _Field, n_runs, max_cells, obs=None) -> s.Forecast:
        rng = _rng("fc", night)
        w = _window(night)
        risk = _risk(night)
        hours = [w.start + timedelta(hours=h) for h in range(15)]
        peak = rng.uniform(3, 9)
        hourly = [
            s.HourlyRisk(time=t, risk=float(np.round(risk * np.exp(-((h - peak) ** 2) / 8), 1)))
            for h, t in enumerate(hours)
        ]
        base_dir = rng.uniform(100, 170)
        wind = [
            s.LevelWind(
                level_hpa=lv,
                speed_ms=float(np.round(rng.uniform(6, 15) * m, 1)),
                dir_from_deg=float(np.round((base_dir + rng.normal(0, 15)) % 360, 0)),
            )
            for lv, m in ((850, 1.0), (700, 1.5), (500, 2.2))
        ]
        lt = float(np.round(rng.uniform(0.6, 0.85), 3))
        back = float(np.round((1 - lt) * rng.uniform(0.4, 0.8), 3))
        eta_flat = f.eta.ravel()
        grid = _cells_fc(
            f.grid,
            f.p,
            max_cells,
            lambda i, p: s.CellProps(p=float(p), eta=datetime.fromtimestamp(eta_flat[i], _tz())),
        )
        return s.Forecast(
            night=night,
            window=w,
            risk_index=risk,
            risk_hourly=hourly,
            wind=wind,
            cell_size_km=f.grid.cell_m / 1000,
            grid=grid,
            grid_mass=round(min(1.0, sum(c.properties.p for c in grid.features)), 4),
            stats=s.EnsembleStats(
                n_runs=n_runs,
                share_landed_lt=lt,
                share_back_to_by=back,
                share_other=float(np.round(1 - lt - back, 3)),
                flagged_runs=int(rng.integers(0, max(1, n_runs // 200))),
            ),
            conditioned_on=obs,
            meta=_meta(_wind_source(night)),
        )

    def forecast(self, night, n_runs, max_cells):
        _check_night(night)
        return self._forecast_from(night, _balloon_field(night), n_runs, max_cells)

    def observe(self, obs, n_runs, max_cells):
        _check_night(obs.night)
        f = _condition(_balloon_field(obs.night), obs)
        return self._forecast_from(obs.night, f, n_runs, max_cells, obs)

    # --- patrols ----------------------------------------------------------------
    def patrols(self, req):
        _check_night(req.night)
        ip = load_params()["interception"]
        helper = tuple(req.helper_time_min or ip["helper_time_min"])
        f = _balloon_field(req.night)
        if req.observation:
            f = _condition(f, req.observation)
        idx = top_mass_cells(f.p, 0.99, 5000)
        x, y = (a.ravel()[idx] for a in f.grid.centers())
        p = f.p.ravel()[idx]

        if req.units:
            units = req.units
        else:
            st, n = _stations(), req.n_patrols or ip["n_patrols"]
            units = [
                s.Unit(
                    id=f"{st[i % len(st)]['id']}-{i // len(st) + 1}",
                    lat=st[i % len(st)]["lat"],
                    lon=st[i % len(st)]["lon"],
                )
                for i in range(n)
            ]
        ux, uy = to_metric(np.array([u.lon for u in units]), np.array([u.lat for u in units]))
        baseline = coverage(ux, uy, x, y, p, helper)

        chosen, gains = greedy_positions(x, y, p, len(units), helper)
        cx, cy = x[chosen], y[chosen]
        dist = np.hypot(ux[:, None] - cx[None, :], uy[:, None] - cy[None, :]) / 1000
        rows, cols = linear_sum_assignment(dist)
        clon, clat = to_lonlat(cx, cy)

        positions, routes = [], []
        for r, c in zip(rows, cols):
            u = units[r]
            d_km = float(dist[r, c] * DETOUR)
            positions.append(
                s.Feature(
                    id=u.id,
                    geometry=s.Point(
                        coordinates=(round(float(clon[c]), 5), round(float(clat[c]), 5))
                    ),
                    properties=s.PositionProps(unit_id=u.id, coverage=round(gains[c], 4)),
                )
            )
            routes.append(
                s.Feature(
                    id=u.id,
                    geometry=s.LineString(
                        coordinates=[
                            (u.lon, u.lat),
                            (round(float(clon[c]), 5), round(float(clat[c]), 5)),
                        ]
                    ),
                    properties=s.RouteProps(
                        unit_id=u.id,
                        distance_km=round(d_km, 2),
                        duration_min=round(float(travel_min(np.array(dist[r, c]))), 1),
                    ),
                )
            )
        return s.PatrolPlan(
            night=req.night,
            positions=s.FeatureCollection(features=positions),
            routes=s.FeatureCollection(features=routes),
            expected_coverage=round(coverage(cx, cy, x, y, p, helper), 4),
            baseline_coverage=round(baseline, 4),
            meta=_meta(_wind_source(req.night)),
        )

    # --- backtrack --------------------------------------------------------------
    def backtrack(self, lat, lon, time, max_cells):
        rng = _rng("bt", round(lat, 3), round(lon, 3), time.date())
        aoi = load_params()["aoi"]
        grid = make_grid(2000)
        x, y = grid.centers()
        k = int(rng.integers(2, 4))
        bearing = np.radians(rng.uniform(110, 170, k))  # launch lies to the SE (Belarus side)
        dist = rng.uniform(40, 120, k)
        clat = np.clip(
            lat + dist * np.cos(bearing) / 111, aoi["lat_min"] + 0.1, aoi["lat_max"] - 0.1
        )
        clon = np.clip(
            lon + dist * np.sin(bearing) / (111 * np.cos(np.radians(lat))),
            aoi["lon_min"] + 0.1,
            aoi["lon_max"] - 0.1,
        )
        cxy = list(zip(*to_metric(clon, clat)))
        sig = rng.uniform(6_000, 15_000, k)
        w = rng.dirichlet(np.ones(k))
        dens, _ = _gauss_mix(x, y, cxy, sig, w)
        p = dens / dens.sum()
        radius = 15.0
        hot = []
        for rank, j in enumerate(np.argsort(w)[::-1], start=1):
            mass = p[np.hypot(x - cxy[j][0], y - cxy[j][1]) <= radius * 1000].sum()
            hot.append(
                s.Feature(
                    id=rank,
                    geometry=s.Point(
                        coordinates=(round(float(clon[j]), 5), round(float(clat[j]), 5))
                    ),
                    properties=s.HotspotProps(rank=rank, p=round(float(mass), 4), radius_km=radius),
                )
            )
        return s.Backtrack(
            find=s.Point(coordinates=(lon, lat)),
            time=time,
            cell_size_km=2.0,
            launch_density=_cells_fc(grid, p, max_cells, lambda i, v: s.DensityProps(p=float(v))),
            hotspots=s.FeatureCollection(features=hot),
            meta=_meta("ERA5"),
        )

    # --- drones -----------------------------------------------------------------
    def drones(self, night, max_cells):
        _check_night(night)
        rng = _rng("drone", night)
        grid = make_grid(
            load_params()["grid"]["drone_cell_m"],
            {"lon_min": 23.3, "lon_max": 27.0, "lat_min": 53.8, "lat_max": 55.8},
        )
        x, y = grid.centers()
        lat, lon = map(np.array, zip(*DRONE_ANCHORS))
        cxy = list(zip(*to_metric(lon, lat)))
        sig = rng.uniform(2_500, 6_000, len(DRONE_ANCHORS))
        w = rng.dirichlet(np.ones(len(DRONE_ANCHORS)) * 2)
        dens, _ = _gauss_mix(x, y, cxy, sig, w)
        p = dens / dens.sum()
        score = np.log(np.maximum(dens, 1e-12))
        p_fly = float(rng.choice([0.1, 0.5, 1.0], p=[0.2, 0.3, 0.5]))
        score_flat = score.ravel()
        return s.DroneHotspots(
            night=night,
            drone_risk=float(np.round(p_fly * rng.uniform(40, 100), 1)),
            p_fly=p_fly,
            cell_size_m=grid.cell_m,
            hotspots=_cells_fc(
                grid,
                p,
                max_cells,
                lambda i, v: s.DroneCellProps(p=float(v), score=round(float(score_flat[i]), 3)),
            ),
            weights={
                k: 1.0
                for k in (
                    "dist_border",
                    "landcover",
                    "minor_road",
                    "settlement",
                    "border_infra",
                    "slope",
                    "historical_kde",
                )
            },
            meta=_meta(_wind_source(night)),
        )

    # --- validate ---------------------------------------------------------------
    def validate(self, start, end):
        nights = sorted(
            d for d in map(date.fromisoformat, load_params()["demo_nights"]) if start <= d <= end
        )
        scores = []
        for d in nights:
            r = _rng("val", d)
            t10 = r.uniform(0.2, 0.5)
            t20 = min(1, t10 + r.uniform(0.1, 0.25))
            t30 = min(1, t20 + r.uniform(0.05, 0.2))
            scores.append(
                s.NightScore(
                    night=d,
                    n_finds=int(r.integers(3, 30)),
                    hit_top10=round(t10, 3),
                    hit_top20=round(t20, 3),
                    hit_top30=round(t30, 3),
                    area_norm_score=round(r.uniform(1.5, 4), 2),
                )
            )
        mean = lambda a: round(float(np.mean(a)), 3) if a else 0.0
        t20s = [n.hit_top20 for n in scores]
        return s.Validation(
            nights=scores,
            summary=s.ValidationSummary(
                hit_rate_top10=mean([n.hit_top10 for n in scores]),
                hit_rate_top20=mean(t20s),
                hit_rate_top30=mean([n.hit_top30 for n in scores]),
                baseline_climatology_top20=round(mean(t20s) * 0.6, 3),
                baseline_single_traj_top20=round(mean(t20s) * 0.45, 3),
            ),
            meta=_meta("ERA5"),
        )
