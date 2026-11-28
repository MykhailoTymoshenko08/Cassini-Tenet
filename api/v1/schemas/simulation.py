"""/simulate, /assimilate and /backtrack contracts."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any

from pydantic import AwareDatetime, BaseModel, Field

from api.v1.schemas.common import LatLon, Meta
from api.v1.schemas.geojson import AreaGeometry, Feature, FeatureCollection, Point

Share = Annotated[float, Field(ge=0, le=1)]

# --- shared layers ---------------------------------------------------------------


class ParticleProps(BaseModel):
    id: int = Field(description="Stable within one simulation")
    weight: Share = Field(description="Particle weight; weights of the returned particles sum to 1")
    landed_at: datetime | None = Field(description="Landing time, UTC")
    flight_duration_min: float | None = Field(description="Launch to landing, minutes")


class ParticleFeature(Feature[Point, ParticleProps]):
    pass


class ParticleCollection(FeatureCollection[Point, ParticleProps]):
    features: list[ParticleFeature]


class ContourProps(BaseModel):
    level: float = Field(
        description="Probability mass inside the contour: 0.5, 0.8 or 0.95. "
        "Higher level = larger area; every level contains the lower ones."
    )
    area_km2: float = Field(ge=0)


class ContourFeature(Feature[AreaGeometry, ContourProps]):
    pass


class ContourCollection(FeatureCollection[AreaGeometry, ContourProps]):
    features: list[ContourFeature] = Field(description="One feature per level, ascending level")


class HeatmapProps(BaseModel):
    intensity: Share = Field(description="Relative landing density, 1 = densest cell")


class HeatmapFeature(Feature[Point, HeatmapProps]):
    pass


class HeatmapCollection(FeatureCollection[Point, HeatmapProps]):
    features: list[HeatmapFeature]


class AirportRisk(BaseModel):
    probability: Share = Field(description="Share of trajectories that cross the airport buffer")
    buffer_km: float


class SimulationStats(BaseModel):
    zone80_area_km2: float = Field(ge=0, description="Area of the 0.8 contour")
    airport_risk: AirportRisk
    share_in_lithuania: Share = Field(description="Share of landings inside Lithuania")
    share_back_to_belarus: Share = Field(description="Share of landings inside Belarus")
    share_outside_lithuania: Share = Field(
        description="Share of landings in OTHER countries (Latvia, Poland, Russia), "
        "excluding Belarus. share_in_lithuania + share_back_to_belarus + "
        "share_outside_lithuania = 1"
    )


class LandcoverShares(BaseModel):
    """Shares of the area by land-cover class; they sum to 1."""

    forest: Share
    agricultural: Share
    wetland: Share
    urban: Share
    water: Share
    other: Share


# --- /simulate -------------------------------------------------------------------


class SimulateRequest(BaseModel):
    night: date = Field(description="Date of the evening the night starts (Europe/Vilnius)")
    n_particles: int = Field(2000, ge=100, le=20000, description="Particles to simulate")
    seed: int | None = Field(None, ge=0, description="Default: derived from night")
    params: dict[str, Any] = Field(
        default_factory=dict, description="Free-form, passed through to the model"
    )


class SimulationResponse(BaseModel):
    simulation_id: str = Field(description="Use in /assimilate and /plan")
    night: date
    seed: int
    n_particles: int = Field(description="Particles simulated (the response holds at most 2000)")
    particles: ParticleCollection
    contours: ContourCollection
    heatmap: HeatmapCollection
    stats: SimulationStats
    landcover_summary: LandcoverShares = Field(description="Land cover inside the 0.8 contour")
    meta: Meta


# --- /assimilate -----------------------------------------------------------------


class Observation(LatLon):
    time: AwareDatetime = Field(description="ISO 8601 with offset")
    altitude_m: float | None = Field(None, ge=0, le=20000)
    sigma_km: float = Field(1.5, gt=0, le=20, description="Horizontal position error (1 sigma)")
    synthetic: bool = Field(True, description="True for a made-up demo radar contact")
    last_contact: bool = Field(
        False,
        description="Radar lost the target here because it started descending (end of the radar "
        "track); the real model then conditions on 'descending from this contact on'",
    )


class AssimilateRequest(BaseModel):
    simulation_id: str
    observation: Observation


class BeforeAfter(BaseModel):
    zone80_area_km2_before: float
    zone80_area_km2_after: float
    reduction_pct: float = Field(description="100 * (before - after) / before")


class AssimilationResponse(SimulationResponse):
    parent_simulation_id: str = Field(description="The simulation the observation was applied to")
    observation: Observation
    before_after: BeforeAfter


# --- /backtrack ------------------------------------------------------------------


class Find(LatLon):
    time: AwareDatetime = Field(description="When the cargo was found (or landed), with offset")


class BacktrackFind(LatLon):
    time: AwareDatetime | None = Field(
        None,
        description="When the cargo was found, with offset; landings are taken before it. "
        "Null: landing times are sampled over the incident night (17:00-04:00 local)",
    )
    night: date | None = Field(
        None, description="Incident night (evening date) when time is null; default: demo night"
    )


class BacktrackRequest(BaseModel):
    find: BacktrackFind
    n_particles: int = Field(1000, ge=100, le=20000)
    seed: int | None = Field(None, ge=0, description="Default: derived from the find")


class LaunchPointProps(BaseModel):
    id: int
    weight: Share
    launched_at: datetime | None = Field(description="Launch time, UTC")
    flight_duration_min: float | None


class LaunchPointFeature(Feature[Point, LaunchPointProps]):
    pass


class LaunchPointCollection(FeatureCollection[Point, LaunchPointProps]):
    features: list[LaunchPointFeature]


class Hotspot(LatLon):
    rank: int = Field(description="1 = most likely")
    share: Share = Field(description="Share of launch points within radius_km of this hotspot")
    radius_km: float


class BacktrackResponse(BaseModel):
    find: BacktrackFind
    launch_contours: ContourCollection
    launch_points: LaunchPointCollection
    top_hotspots: list[Hotspot]
    share_in_belarus: Share = Field(description="Share of launch points inside Belarus")
    # null only for backtracks stored by POST /finds before these fields existed
    n_traced: int | None = Field(
        None, description="Backward tracks run from the find (all of them, any endpoint)"
    )
    n_launch_points: int | None = Field(
        None,
        description="Backward tracks kept as launch points (the model keeps those ending in "
        "Belarus); launch_points shows a subsample of them",
    )
    share_in_belarus_all: Share | None = Field(
        None,
        description="Share of ALL backward tracks that end in Belarus. share_in_belarus is over the "
        "kept launch points and is 1 by construction for the model backends",
    )
    meta: Meta
