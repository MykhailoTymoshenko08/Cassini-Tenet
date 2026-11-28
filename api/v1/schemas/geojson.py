"""Minimal typed GeoJSON (RFC 7946). Coordinates are [lon, lat] in EPSG:4326."""

from __future__ import annotations

from typing import Annotated, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

Lon = Annotated[float, Field(ge=-180, le=180)]
Lat = Annotated[float, Field(ge=-90, le=90)]
Position = tuple[Lon, Lat]  # [lon, lat]
LinearRing = Annotated[list[Position], Field(min_length=4)]


class _GeoModel(BaseModel):
    # `type` has a default but is always present in responses: mark it required in OpenAPI
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class Point(_GeoModel):
    type: Literal["Point"] = "Point"
    coordinates: Position


class LineString(_GeoModel):
    type: Literal["LineString"] = "LineString"
    coordinates: Annotated[list[Position], Field(min_length=2)]


class Polygon(_GeoModel):
    type: Literal["Polygon"] = "Polygon"
    coordinates: Annotated[list[LinearRing], Field(min_length=1)]


class MultiPolygon(_GeoModel):
    type: Literal["MultiPolygon"] = "MultiPolygon"
    coordinates: Annotated[
        list[Annotated[list[LinearRing], Field(min_length=1)]], Field(min_length=1)
    ]


AreaGeometry = Annotated[Polygon | MultiPolygon, Field(discriminator="type")]

G = TypeVar("G")
P = TypeVar("P")


class Feature(_GeoModel, Generic[G, P]):
    type: Literal["Feature"] = "Feature"
    id: str | int = Field(description="Unique within the collection; integer where possible")
    geometry: G
    properties: P


class FeatureCollection(_GeoModel, Generic[G, P]):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[Feature[G, P]]
