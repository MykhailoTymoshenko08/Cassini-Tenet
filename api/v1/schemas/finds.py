"""/finds and /validate contracts."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from api.v1.schemas.common import OUTPUT_CONFIG, Meta
from api.v1.schemas.geojson import Feature, FeatureCollection, Lat, Lon, Point
from api.v1.schemas.simulation import BacktrackResponse, ContourCollection, Hotspot

Share = Annotated[float, Field(ge=0, le=1)]


FindType = Literal["balloon", "drone", "cache", "pickup", "unknown"]
FindPrecision = Literal["point", "village", "district", "district-set", "none"]
Country = Literal["LT", "LV"]
FindOrigin = Literal["historical", "field_report"]
PositionSource = Literal["gnss", "map_click"]

# rev 11 additions: always sent, but optional in the schema (additive contract)
FIND_PROPS_ADDED = (
    "origin", "position_source", "accuracy_m", "backtrack_id", "position_note", "synthetic",
)  # fmt: skip


def _find_props_schema(schema):
    schema["required"] = [n for n in schema.get("required", []) if n not in FIND_PROPS_ADDED]
    for n in FIND_PROPS_ADDED:  # a default makes openapi-typescript emit a required TS field
        schema["properties"][n].pop("default", None)


class FindProps(BaseModel):
    model_config = ConfigDict(**OUTPUT_CONFIG, json_schema_extra=_find_props_schema)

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
    in_aoi: bool = Field(description="Position is inside the area of interest; false when null")
    origin: FindOrigin = Field(
        "historical",
        description="historical: row of data/history/finds.csv; field_report: POST /finds",
    )
    position_source: PositionSource | None = Field(
        None, description="field_report only: gnss (phone fix) or map_click (demo); else null"
    )
    accuracy_m: float | None = Field(
        None, description="field_report only: reported GNSS horizontal accuracy, metres"
    )
    backtrack_id: str | None = Field(
        None, description="Stored backtrack for this find (GET /finds/{event_id}); null if none"
    )
    position_note: str | None = Field(
        None,
        description="UI text after 'Position: ': 'GNSS (Galileo-enabled)' or 'Map click (demo)'. "
        "Never claims the fix was Galileo-verified",
    )
    synthetic: bool = Field(
        False, description="True for a map_click (demo) report; show a 'synthetic' label"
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


# --- field reports: POST /finds, GET /finds/{event_id}, GET /launch-stats ------------


class FieldFindRequest(BaseModel):
    lat: Lat
    lon: Lon
    time: AwareDatetime = Field(
        description="When the find was made, with offset. At most 10 min in the future; at most "
        "14 days old for gnss (map_click demo replays may be older)"
    )
    accuracy_m: float = Field(
        gt=0, le=5000, description="GNSS horizontal accuracy (browser coords.accuracy), metres"
    )
    position_source: PositionSource = Field(
        "gnss", description="gnss: phone fix; map_click: demo click on the map (synthetic)"
    )
    type: FindType = "balloon"
    packs: int | None = Field(None, ge=0, description="Number of cigarette packs")
    notes: str | None = Field(None, max_length=500)
    client_request_id: str | None = Field(
        None,
        min_length=1,
        max_length=128,
        description="Idempotency key: a repeat with the same key returns the stored report (200)",
    )


class LaunchStatsSummary(BaseModel):
    model_config = OUTPUT_CONFIG

    n_finds_used: int = Field(description="Finds whose backtrack is in the aggregate")
    top_hotspots: list[Hotspot] = Field(description="Peaks of the combined launch evidence")
    updated_at: datetime | None = Field(description="UTC; null when no find is used yet")


class FieldFindResponse(BaseModel):
    meta: Meta
    find: FindFeature = Field(description="Same Feature schema as GET /finds")
    backtrack: BacktrackResponse | None = Field(
        description="Same body as POST /backtrack; null when the backtrack failed (see warnings)"
    )
    launch_stats: LaunchStatsSummary


class FindDetailResponse(BaseModel):
    meta: Meta
    find: FindFeature
    backtrack: BacktrackResponse | None = Field(
        description="Stored backtrack; null for historical finds and failed backtracks"
    )


class LaunchStatsResponse(LaunchStatsSummary):
    n_synthetic_finds: int = Field(description="Of n_finds_used, map_click (demo) reports")
    launch_density: ContourCollection = Field(
        description="Combined launch-area contours (same schema as backtrack launch_contours); "
        "empty when n_finds_used = 0"
    )
    meta: Meta


class DeleteFindsResponse(BaseModel):
    deleted: int = Field(description="Field reports removed")
    meta: Meta


class ValidateRequest(BaseModel):
    simulation_id: str = Field(description="From /simulate (or /assimilate)")
    types: list[FindType] | None = Field(
        None,
        description="Only these find types in the LEGACY fields (n_finds ... finds). "
        "Omitted = all types. Does not affect `scored` or `district_lift`.",
    )


class ScoredValidation(BaseModel):
    """Hit rates on finds that are real landing points with usable precision."""

    n_finds: int = Field(description="Finds used (= len(finds_used))")
    hit_rate_top20: Share | None = Field(description="null when n_finds = 0")
    hit_rate_top50: Share | None
    baseline_single_trajectory_top20: Share | None
    baseline_single_trajectory_top50: Share | None
    finds_used: list[str] = Field(
        description="event_ids: type balloon, country LT, precision point/village/district, "
        "with a position inside the AOI"
    )


class DistrictLiftEntry(BaseModel):
    event_id: str
    municipalities: list[str]
    p_mass: Share = Field(description="Forecast landing probability inside the municipalities")
    area_share: Share = Field(
        description="Their area as a share of Lithuania inside the AOI (the reference area)"
    )
    lift: float = Field(
        ge=0, description="p_mass / area_share; > 1 = forecast concentrates on these municipalities"
    )


class DistrictLift(BaseModel):
    n_entries: int = Field(description="Number of entries in finds[]")
    share_lift_gt1: Share | None = Field(
        description="Share of entries with lift > 1; null when empty. Show as "
        "'lift > 1 in X of N' with X = share_lift_gt1 * n_entries"
    )
    median_lift: float | None = Field(
        description="Median of finds[].lift; null when empty. Show this, not the mean"
    )
    mean_lift: float | None = Field(
        description="Mean of finds[].lift; null when empty. Sensitive to one large lift"
    )
    finds: list[DistrictLiftEntry] = Field(
        description="Balloon finds with precision district or district-set whose municipalities "
        "are known and overlap the reference area"
    )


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
    n_finds: int = Field(
        description="LEGACY (kept for compatibility): finds with night_of = night, all types "
        "or `types`, every find treated as a point"
    )
    n_located: int = Field(description="Finds with a position (mock or real); the denominator")
    sector_km2: float = Field(description="Area of one sector")
    hit_rate_top20: Share | None = Field(description="null when n_located = 0")
    hit_rate_top50: Share | None
    baseline_single_trajectory: HitRates = Field(
        description="Same metric for one deterministic trajectory: equal-area disc around "
        "its landing point (20 or 50 sectors)"
    )
    finds: list[FindHit]
    scored: ScoredValidation = Field(description="Use this in the UI and the pitch")
    district_lift: DistrictLift = Field(description="Use this in the UI and the pitch")
    meta: Meta
