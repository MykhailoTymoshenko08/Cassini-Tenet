"""/plan contract: crew routes, road checkpoints, KPIs."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from api.v1.schemas.common import LatLon, Meta, NamedPlace
from api.v1.schemas.geojson import Feature, FeatureCollection, LineString, Point

Share = Annotated[float, Field(ge=0, le=1)]
AccessType = Literal["road", "track", "offroad"]
RoadClass = Literal[
    "motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "track"
]


class Crew(LatLon):
    id: str
    synthetic: bool = Field(True, description="True for made-up demo crews")


class PlanRequest(BaseModel):
    simulation_id: str = Field(description="From /simulate or /assimilate")
    crews: Annotated[list[Crew], Field(min_length=1, max_length=50)]
    collector_origins: list[NamedPlace] | None = Field(
        None, description="Default: scenario collector origins"
    )
    n_checkpoints: int = Field(3, ge=1, le=10)
    target_level: Literal[0.5, 0.8, 0.95] = Field(0.8, description="Contour to plan on")


class TargetProps(BaseModel):
    p: Share = Field(description="Landing probability mass in the 1 km target sector")
    access_type: AccessType


class TargetFeature(Feature[Point, TargetProps]):
    pass


class RouteProps(BaseModel):
    crew_id: str
    eta_min: float = Field(description="dispatch_min + drive_min + walk_min")
    dispatch_min: float = Field(description="Fixed dispatch delay before driving")
    drive_min: float
    walk_min: float = Field(description="Last leg on foot; 0 when the target is on a road/track")
    distance_km: float = Field(description="Total path length (drive + walk)")
    is_assigned: bool = Field(description="True for the one crew sent to the target (lowest ETA)")


class RouteFeature(Feature[LineString, RouteProps]):
    pass


class RouteCollection(FeatureCollection[LineString, RouteProps]):
    features: list[RouteFeature]


class CheckpointProps(BaseModel):
    rank: int = Field(description="Greedy pick order: 1 = largest added coverage")
    covers_share: Share = Field(description="Share of likely collector routes through this point")
    road_name: str
    road_class: RoadClass


class CheckpointFeature(Feature[Point, CheckpointProps]):
    pass


class CheckpointCollection(FeatureCollection[Point, CheckpointProps]):
    features: list[CheckpointFeature]


class PlanKpi(BaseModel):
    crew_eta_min: float = Field(description="ETA of the assigned crew")
    collector_eta_min: float = Field(description="Fastest collector ETA to the target")
    margin_min: float = Field(description="collector_eta_min - crew_eta_min; > 0 = crew is first")
    checkpoints_coverage: Share = Field(
        description="Share of collector routes through at least one checkpoint"
    )


class PlanResponse(BaseModel):
    simulation_id: str
    target: TargetFeature
    routes: RouteCollection = Field(description="One route per crew, all to the target")
    checkpoints: CheckpointCollection
    collector_eta_min: float
    kpi: PlanKpi
    meta: Meta
