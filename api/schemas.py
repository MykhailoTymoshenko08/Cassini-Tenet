"""API contract with the frontend. See docs/api.md.

Conventions:
- Coordinates: EPSG:4326, GeoJSON order [lon, lat].
- `night`: date of the evening the night starts (Europe/Vilnius). Window 18:00 -> 08:00 next day.
- Times: ISO 8601 with UTC offset.
- Probabilities 0..1; risk indices 0..100; speeds m/s; distances km; durations minutes.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, Field

# --- GeoJSON (minimal, typed) --------------------------------------------------

Position = tuple[float, float]  # [lon, lat]


class Point(BaseModel):
    type: Literal["Point"] = "Point"
    coordinates: Position


class LineString(BaseModel):
    type: Literal["LineString"] = "LineString"
    coordinates: list[Position]


class Polygon(BaseModel):
    type: Literal["Polygon"] = "Polygon"
    coordinates: list[list[Position]]


G = TypeVar("G")
P = TypeVar("P")


class Feature(BaseModel, Generic[G, P]):
    type: Literal["Feature"] = "Feature"
    id: str | int | None = None
    geometry: G
    properties: P


class FeatureCollection(BaseModel, Generic[G, P]):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[Feature[G, P]]


# --- Common -------------------------------------------------------------------

Source = Literal["mock", "model"]
WindSource = Literal["ERA5", "ECMWF-ENS", "HRES", "none"]


class Meta(BaseModel):
    source: Source = Field(description="'mock' = synthetic placeholder data, not a forecast")
    generated_at: datetime
    wind_source: WindSource = "none"


class BBox(BaseModel):
    lon_min: float
    lon_max: float
    lat_min: float
    lat_max: float


class TimeWindow(BaseModel):
    start: datetime
    end: datetime


# --- /api/health, /api/config --------------------------------------------------


class Health(BaseModel):
    status: Literal["ok"]
    version: str
    provider: Source


class StationProps(BaseModel):
    id: str
    name: str


class Defaults(BaseModel):
    n_runs: int
    n_patrols: int
    helper_time_min: tuple[float, float]
    observe_radius_km: float


class AppConfig(BaseModel):
    aoi: BBox
    timezone: str
    balloon_cell_km: float
    drone_cell_m: float
    demo_nights: list[date]
    defaults: Defaults
    stations: FeatureCollection[Point, StationProps] = Field(
        description="Default patrol start points (baseline for coverage)"
    )


# --- /api/nights ---------------------------------------------------------------


class NightSummary(BaseModel):
    night: date
    balloon_risk: float = Field(ge=0, le=100)
    drone_risk: float = Field(ge=0, le=100)
    wind_from_by: bool = Field(description="Mid-level wind blows from Belarus into Lithuania")
    is_demo: bool


class NightList(BaseModel):
    nights: list[NightSummary]
    meta: Meta


# --- /api/forecast, /api/observe -----------------------------------------------


class CellProps(BaseModel):
    p: float = Field(ge=0, le=1, description="P(landing in cell)")
    eta: datetime | None = Field(None, description="Mean expected arrival time")


class HourlyRisk(BaseModel):
    time: datetime
    risk: float = Field(ge=0, le=100)


class LevelWind(BaseModel):
    level_hpa: int
    speed_ms: float
    dir_from_deg: float = Field(description="Meteorological direction the wind blows FROM")


class EnsembleStats(BaseModel):
    n_runs: int
    share_landed_lt: float
    share_back_to_by: float
    share_other: float = Field(description="Landed in LV/PL or elsewhere")
    flagged_runs: int = Field(description="Runs flagged by sanity checks")


class ObservationIn(BaseModel):
    night: date
    lat: float
    lon: float
    time: datetime
    radius_km: float = Field(10, gt=0)


class Forecast(BaseModel):
    night: date
    window: TimeWindow
    risk_index: float = Field(ge=0, le=100)
    risk_hourly: list[HourlyRisk]
    wind: list[LevelWind]
    cell_size_km: float
    grid: FeatureCollection[Polygon, CellProps] = Field(
        description="Sparse: only cells holding the top 99% of mass, capped at max_cells"
    )
    grid_mass: float = Field(ge=0, le=1, description="Sum of p over the returned cells")
    stats: EnsembleStats
    conditioned_on: ObservationIn | None = None
    meta: Meta


# --- /api/patrols --------------------------------------------------------------


class Unit(BaseModel):
    id: str
    lat: float
    lon: float


class PatrolRequest(BaseModel):
    night: date
    units: list[Unit] | None = Field(None, description="Start positions; default = stations")
    n_patrols: int | None = Field(None, ge=1, le=50, description="Used when units is omitted")
    helper_time_min: tuple[float, float] | None = None
    observation: ObservationIn | None = Field(None, description="Plan on conditioned forecast")


class PositionProps(BaseModel):
    unit_id: str
    coverage: float = Field(description="Expected share of tonight's cargo this unit adds")


class RouteProps(BaseModel):
    unit_id: str
    distance_km: float
    duration_min: float


class PatrolPlan(BaseModel):
    night: date
    positions: FeatureCollection[Point, PositionProps]
    routes: FeatureCollection[LineString, RouteProps]
    expected_coverage: float = Field(ge=0, le=1)
    baseline_coverage: float = Field(ge=0, le=1, description="Patrols parked at start points")
    meta: Meta


# --- /api/backtrack ------------------------------------------------------------


class DensityProps(BaseModel):
    p: float = Field(ge=0, le=1)


class HotspotProps(BaseModel):
    rank: int
    p: float = Field(ge=0, le=1, description="Probability mass within radius_km")
    radius_km: float


class Backtrack(BaseModel):
    find: Point
    time: datetime
    cell_size_km: float
    launch_density: FeatureCollection[Polygon, DensityProps]
    hotspots: FeatureCollection[Point, HotspotProps]
    meta: Meta


# --- /api/drones ---------------------------------------------------------------


class DroneCellProps(BaseModel):
    p: float = Field(ge=0, le=1, description="Normalised touchdown probability")
    score: float = Field(description="Raw suitability score before normalisation")


class DroneHotspots(BaseModel):
    night: date
    drone_risk: float = Field(ge=0, le=100)
    p_fly: float = Field(ge=0, le=1, description="Weather gate for the night")
    cell_size_m: float
    hotspots: FeatureCollection[Polygon, DroneCellProps]
    weights: dict[str, float]
    meta: Meta


# --- /api/validate -------------------------------------------------------------


class NightScore(BaseModel):
    night: date
    n_finds: int
    hit_top10: float
    hit_top20: float
    hit_top30: float
    area_norm_score: float


class ValidationSummary(BaseModel):
    hit_rate_top10: float
    hit_rate_top20: float
    hit_rate_top30: float
    baseline_climatology_top20: float
    baseline_single_traj_top20: float


class Validation(BaseModel):
    nights: list[NightScore]
    summary: ValidationSummary
    meta: Meta


# --- /api/finds ----------------------------------------------------------------


class FindProps(BaseModel):
    date: date
    night: date | None
    kind: Literal["balloon", "drone"]
    district: str | None
    village: str | None
    count: int | None
    cargo: str | None
    precision: Literal["point", "village", "district"]
    source_url: str


class Finds(BaseModel):
    finds: FeatureCollection[Point | None, FindProps] = Field(
        description="geometry is null when only the district is known"
    )
