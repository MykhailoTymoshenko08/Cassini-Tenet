"""RoutingService: crew routes and road checkpoints.

Select with env ROUTING_BACKEND=mock|osm (default mock).
- mock: api/v1/mocks/routing.py
- osm: api/v1/services/osm_routing.py (OSM road graph, scipy Dijkstra, route-hitting
  checkpoints, min-cut for small zones); falls back to the mock when the graph is missing.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Literal, Protocol

from shapely.geometry.base import BaseGeometry

from api.v1.services import BackendNotAvailable

AccessType = Literal["road", "track", "offroad"]


@dataclass
class Place:
    lon: float
    lat: float
    id: str = ""
    name: str = ""


@dataclass
class RouteTarget:
    lon: float
    lat: float
    access_type: AccessType = "road"


@dataclass
class Route:
    coords: list[tuple[float, float]]  # [lon, lat], start to target; last leg on foot if walk_km
    dispatch_min: float
    drive_min: float
    walk_min: float
    drive_km: float
    walk_km: float
    walk_from: int | None = None  # index in coords where the walk leg starts; None = no walk
    access_type: AccessType | None = None  # from the road network; None = backend has no idea
    source: str = "mock"

    def segments(self) -> list[tuple[str, list[tuple[float, float]], float]]:
        """[(mode, coords, minutes)]: one 'drive' leg, then a 'walk' leg when there is one."""
        if self.walk_from is None:
            return [("drive", self.coords, self.drive_min)]
        return [
            ("drive", self.coords[: self.walk_from + 1], self.drive_min),
            ("walk", self.coords[self.walk_from :], self.walk_min),
        ]

    @property
    def eta_min(self) -> float:
        return self.dispatch_min + self.drive_min + self.walk_min

    @property
    def distance_km(self) -> float:
        return self.drive_km + self.walk_km


@dataclass
class Checkpoint:
    lon: float
    lat: float
    rank: int
    covers_share: float
    road_name: str
    road_class: str
    method: Literal["route_hitting", "min_cut"] | None = None  # None for the mock
    ring_km: float | None = None  # min_cut: radius of the ring the cut separates the zone from
    feasible: bool | None = None  # set by the planner: a crew gets there before collectors


@dataclass
class CheckpointPlan:
    checkpoints: list[Checkpoint]
    coverage: float  # share of collector routes through >= 1 checkpoint
    leak_share: float | None = None  # share still reaching the zone with checkpoints removed
    leak_share_fast: float | None = None  # same, only re-routes adding < leak_detour_min
    median_detour_added_min: float | None = None  # over leaking routes, weighted
    context: object = field(default=None, repr=False, compare=False)  # backend state, not output
    sealed: bool | None = None
    checkpoints_needed_to_seal: int | None = None
    cut_sizes_by_ring: dict[float, int | None] | None = None
    source: str = "mock"


class RoutingService(Protocol):
    name: Literal["mock", "osm"]  # "mock" also when osm fell back to the mock

    def route(self, start: Place, target: RouteTarget, *, dispatch: bool = True) -> Route:
        """Fastest path. dispatch=False for collectors (no crew dispatch delay)."""
        ...

    def checkpoints(
        self, zone_polygon: BaseGeometry, origins: list[Place], k: int, density=None
    ) -> CheckpointPlan:
        """Up to k road points that cut most likely collector routes from origins into the zone.

        zone_polygon is lon/lat (EPSG:4326). density: optional (x, y, mass) arrays in the
        metric CRS (forecast probability), used to weight targets inside the zone.
        """
        ...


class MockRoutingService:
    name: Literal["mock"] = "mock"
    status = "unavailable"

    def __init__(self, warnings=()):
        self.warnings = tuple(warnings)

    def for_request(self):
        return self

    def route(self, start, target, *, dispatch=True):
        from shapely.geometry import LineString

        from api.v1.errors import ApiError
        from api.v1.mocks.routing import mock_route
        from core.borders import covers_geometry

        result = mock_route(start, target, dispatch=dispatch)
        if not covers_geometry(LineString(result.coords)):
            raise ApiError(
                422, "route_outside_lithuania", "Mock/fallback route leaves Lithuania (+100 m)"
            )
        return result

    def checkpoints(self, zone_polygon, origins, k, density=None):
        from api.v1.mocks.routing import mock_checkpoints

        return mock_checkpoints(zone_polygon, origins, k)

    def alternatives(self, plan, checkpoint, n=8):
        """Replacement points for an infeasible checkpoint: none in the mock."""
        return []

    def reevaluate(self, plan, checkpoints):
        from dataclasses import replace

        return replace(plan, checkpoints=checkpoints)


@lru_cache(maxsize=2)
def _service(name: str) -> RoutingService:
    if name == "mock":
        return MockRoutingService()
    if name == "osm":
        from api.v1.services.osm_routing import OsmRoutingService

        return OsmRoutingService()
    raise BackendNotAvailable(f"ROUTING_BACKEND={name!r} is not available (mock|osm)")


def routing_backend() -> str:
    return os.environ.get("ROUTING_BACKEND", "mock")


def get_routing_service() -> RoutingService:
    return _service(routing_backend())
