"""/plan contract: crew routes, road checkpoints, KPIs."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from api.v1.schemas.common import LatLon, Meta, NamedPlace
from api.v1.schemas.geojson import Feature, FeatureCollection, LineString, Point

Share = Annotated[float, Field(ge=0, le=1)]
AccessType = Literal["road", "track", "offroad"]
CrewRole = Literal["to_cargo", "to_checkpoint"]
TravelMode = Literal["drive", "walk"]
RoadClass = Literal[
    "motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "track"
]


class Crew(LatLon):
    id: str
    synthetic: bool = Field(True, description="True for made-up demo crews")
    agency: Literal["VSAT", "police"] = "VSAT"
    base_name: str | None = None
    base: LatLon | None = None
    stage_radius_km: float = Field(40, gt=0)


class PlanRequest(BaseModel):
    staging: Literal["stations", "forecast"] = Field(
        "forecast",
        description="Forecast stages before the night using only the original /simulate particles",
    )
    simulation_id: str = Field(description="From /simulate or /assimilate")
    crews: Annotated[list[Crew], Field(min_length=1, max_length=50)]
    collector_origins: list[NamedPlace] | None = Field(
        None, description="Default: scenario collector origins"
    )
    n_checkpoints: int = Field(3, ge=1, le=10)
    target_level: Literal[0.5, 0.8, 0.95] = Field(0.8, description="Contour to plan on")
    compare_staging: bool = False
    reach_min: float | None = Field(None, gt=0, description="Forecast staging reach window")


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
    is_assigned: bool = Field(description="True for the to_cargo crew (lowest ETA to the target)")
    role: CrewRole = Field(description="to_cargo: drives to the target; to_checkpoint: road block")
    checkpoint_rank: int | None = Field(
        description="Rank of the checkpoint this crew drives to; null for to_cargo"
    )


class RouteFeature(Feature[LineString, RouteProps]):
    pass


class RouteCollection(FeatureCollection[LineString, RouteProps]):
    features: list[RouteFeature]


class RouteSegmentProps(BaseModel):
    crew_id: str
    mode: TravelMode
    minutes: float = Field(description="Travel time of this segment (dispatch delay not included)")


class RouteSegmentFeature(Feature[LineString, RouteSegmentProps]):
    pass


class RouteSegmentCollection(FeatureCollection[LineString, RouteSegmentProps]):
    features: list[RouteSegmentFeature]


class CheckpointProps(BaseModel):
    rank: int = Field(description="Greedy pick order: 1 = largest added coverage")
    covers_share: Share = Field(description="Share of likely collector routes through this point")
    road_name: str
    road_class: RoadClass
    method: Literal["route_hitting", "min_cut"] | None = Field(
        None,
        description="How the point was found (ROUTING_BACKEND=osm): route_hitting = greedy "
        "coverage of likely collector routes; min_cut = exact minimum node cut around a "
        "small zone. null for the mock.",
    )
    ring_km: float | None = Field(
        None,
        description="min_cut only: radius (km), measured from the original contour, of the "
        "ring the cut separates the zone from (smallest cut of 2-15 km). null otherwise",
    )
    feasible: bool | None = Field(
        None,
        description="A crew is assigned and gets there before the fastest collector could "
        "pass (crew ETA < collector ETA to this point). false = no crew or too late",
    )


class CheckpointFeature(Feature[Point, CheckpointProps]):
    pass


class CheckpointCollection(FeatureCollection[Point, CheckpointProps]):
    features: list[CheckpointFeature]


class PlanKpi(BaseModel):
    sealed: bool | None = Field(None, description="True only for a fully staffed exact cut")
    checkpoints_needed_to_seal: int | None = Field(
        None, ge=0, description="Size of the exact cut; null when no admissible cut is known"
    )
    staffed_checkpoints: int | None = Field(None, ge=0, description="Distinct occupied roadblocks")
    leak_share_strict: Share | None = Field(None, description="Alias of checkpoints_leak_share")
    crew_eta_min: float = Field(description="ETA of the assigned crew")
    collector_eta_min: float = Field(description="Fastest collector ETA to the target")
    margin_min: float = Field(description="collector_eta_min - crew_eta_min; > 0 = crew is first")
    checkpoints_coverage: Share = Field(
        description="Share of collector routes through at least one checkpoint"
    )
    checkpoints_leak_share: Share | None = Field(
        None,
        description="Share of collector route weight that still reaches the zone when the "
        "checkpoint nodes are removed and collectors re-route; 0 = complete cut. null for the mock",
    )
    leak_share_fast: Share | None = Field(
        None,
        description="Like checkpoints_leak_share, but only collectors whose re-route adds less "
        "than routing.leak_detour_min (10) minutes. null for the mock",
    )
    feasible_checkpoints: int | None = Field(
        None, ge=0, description="Number of checkpoints with feasible = true"
    )
    median_detour_added_min: float | None = Field(
        None,
        ge=0,
        description="Weighted median of the minutes a leaking collector's re-route adds; "
        "null for the mock or when nothing leaks",
    )


class StagingProps(BaseModel):
    crew_id: str
    synthetic: bool
    mode: Literal["stations", "forecast"]
    from_base_km: float | None = None
    drive_from_base_min: float | None = None
    marginal_share: float | None = None


class StagingFeature(Feature[Point, StagingProps]):
    pass


class StagingCollection(FeatureCollection[Point, StagingProps]):
    features: list[StagingFeature]


class StagingComparisonMode(BaseModel):
    cargo_eta_min: float
    cargo_crew_id: str | None = None
    margin_or_window_note: float
    coverage_reach: Share | None = None


class StagingComparison(BaseModel):
    stations: StagingComparisonMode
    forecast: StagingComparisonMode


class PlanResponse(BaseModel):
    staging_positions: StagingCollection | None = None
    staging_used: Literal["stations", "forecast"] | None = None
    staging_comparison: StagingComparison | None = None
    simulation_id: str
    target: TargetFeature
    routes: RouteCollection = Field(
        description="One route per crew: to_cargo crew to the target, the others to checkpoints"
    )
    route_segments: RouteSegmentCollection = Field(
        description="The same routes split by travel mode: a drive leg, then a walk leg if any"
    )
    checkpoints: CheckpointCollection = Field(
        description="Up to n_checkpoints points (fewer when the road network needs fewer)"
    )
    collector_eta_min: float
    kpi: PlanKpi
    meta: Meta
