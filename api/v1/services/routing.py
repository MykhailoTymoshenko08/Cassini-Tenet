"""RoutingService: crew routes and road checkpoints.

Select with env ROUTING_BACKEND=mock|real (default mock).
TODO(real): OSM road graph (osmnx) for routes; networkx.minimum_node_cut between
'inside zone' and 'outside' supernodes for checkpoints (docs/context.md §5.6-5.7).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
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


@dataclass
class CheckpointPlan:
    checkpoints: list[Checkpoint]
    coverage: float  # share of collector routes through >= 1 checkpoint


class RoutingService(Protocol):
    name: Literal["mock", "real"]

    def route(self, start: Place, target: RouteTarget, *, dispatch: bool = True) -> Route:
        """Fastest path. dispatch=False for collectors (no crew dispatch delay)."""
        ...

    def checkpoints(
        self, zone_polygon: BaseGeometry, origins: list[Place], k: int
    ) -> CheckpointPlan:
        """k road points that cut most likely collector routes from origins into the zone.

        zone_polygon is lon/lat (EPSG:4326).
        """
        ...


class MockRoutingService:
    name: Literal["mock"] = "mock"

    def route(self, start, target, *, dispatch=True):
        from api.v1.mocks.routing import mock_route

        return mock_route(start, target, dispatch=dispatch)

    def checkpoints(self, zone_polygon, origins, k):
        from api.v1.mocks.routing import mock_checkpoints

        return mock_checkpoints(zone_polygon, origins, k)


@lru_cache(maxsize=2)
def _service(name: str) -> RoutingService:
    if name == "mock":
        return MockRoutingService()
    raise BackendNotAvailable(f"ROUTING_BACKEND={name!r} is not implemented yet (only 'mock')")


def routing_backend() -> str:
    return os.environ.get("ROUTING_BACKEND", "mock")


def get_routing_service() -> RoutingService:
    return _service(routing_backend())
