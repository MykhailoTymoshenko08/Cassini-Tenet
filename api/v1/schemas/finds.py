"""/finds and /validate contracts."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from api.v1.schemas.common import OUTPUT_CONFIG, Meta
from api.v1.schemas.geojson import Feature, FeatureCollection, Point

Share = Annotated[float, Field(ge=0, le=1)]


FindType = Literal["balloon", "drone", "cache", "pickup", "unknown"]
FindPrecision = Literal["point", "village", "district", "district-set", "none"]
Country = Literal["LT", "LV"]


class FindProps(BaseModel):
    model_config = OUTPUT_CONFIG

    event_id: str
    type: FindType = Field(
        description="balloon / drone landing, cache (stash, not a landing point), pickup "
        "(collector caught), unknown (balloon or drone not stated)"
    )
    country: Country
    night_of: date | None = Field(description="Evening date of the night; null when unknown")
    report_date: date | None = Field(description="Date of the source report")
    time_local: str | None = Field(
        description="Free text as reported, e.g. '23:45', '22:00-02:00', 'night'"
    )
    municipality: str | None = Field(description="As in the dataset (may list several)")
    municipalities: list[str] = Field(
        description="municipality split on ' / '; several for precision = district-set"
    )
    place: str | None = Field(description="Village / street as reported")
    count: int | None = Field(description="Number of balloons (boxes for caches)")
    packs: int | None = Field(description="Number of cigarette packs")
    found_by: str | None
    precision: FindPrecision = Field(
        description="point: exact spot; village; district: one municipality; "
        "district-set: several municipalities; none: location not stated"
    )
    terrain: str | None
    source_url: str | None
    notes: str | None
    geocoded: bool = Field(
        description="False = position is a mock (municipality centroid + jitter, or the "
        "centroid of the union for district-set), not the place"
    )


class FindFeature(Feature[Point | None, FindProps]):
    pass


class FindsResponse(FeatureCollection[Point | None, FindProps]):
    """GeoJSON FeatureCollection with a `meta` foreign member; usable as a map source as-is."""

    features: list[FindFeature] = Field(
        description="geometry is null when there is no municipality, precision is 'none', "
        "or the municipality is unknown to the geocoder"
    )
    meta: Meta


class ValidateRequest(BaseModel):
    simulation_id: str = Field(description="From /simulate (or /assimilate)")


class HitRates(BaseModel):
    hit_rate_top20: Share | None = Field(description="Share of finds in the top 20 sectors")
    hit_rate_top50: Share | None = Field(description="Share of finds in the top 50 sectors")


class FindHit(BaseModel):
    event_id: str
    geocoded: bool
    sector_rank: int | None = Field(
        description="Rank of the forecast sector the find falls in (1 = most likely); "
        "null when not geocoded or outside every sector with probability > 0"
    )
    in_top20: bool
    in_top50: bool


class ValidationResponse(BaseModel):
    simulation_id: str
    night: date
    n_finds: int = Field(description="Finds with night_of = night")
    n_located: int = Field(description="Finds with a position (mock or real); the denominator")
    sector_km2: float = Field(description="Area of one sector")
    hit_rate_top20: Share | None = Field(description="null when n_located = 0")
    hit_rate_top50: Share | None
    baseline_single_trajectory: HitRates = Field(
        description="Same metric for one deterministic trajectory: equal-area disc around "
        "its landing point (20 or 50 sectors)"
    )
    finds: list[FindHit]
    meta: Meta
