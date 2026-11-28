"""/health, /scenarios and /layers/landcover contracts."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from api.v1.schemas.common import OUTPUT_CONFIG, Bounds, LatLon, Meta, NamedPlace
from api.v1.schemas.finds import FieldFindRequest
from api.v1.schemas.simulation import Observation

LandcoverClass = Literal["forest", "agricultural", "wetland", "urban", "water", "other"]
LandcoverDataset = Literal["CLC2018", "CLC2018_Zenodo", "CLC2018_AquaINFRA", "ESA_WorldCover_2021"]


class Health(BaseModel):
    routing_status: Literal["loading", "ready", "unavailable"] | None = None
    status: Literal["ok"]
    model_backend: Literal["mock", "real", "cached"]
    routing_backend: Literal["mock", "real", "osm"]
    landcover_backend: Literal["mock", "real", "corine"]
    version: str
    meta: Meta


# --- /scenarios ------------------------------------------------------------------


class ScenarioNight(BaseModel):
    night: date = Field(description="Date of the evening the night starts")
    label: str
    balloons_reported: int | None = Field(description="Reported count, null when unknown")
    demo_observation: Observation | None = Field(
        None,
        description="SYNTHETIC radar contact to use for /assimilate in the demo; null if none "
        "(the first of demo_observations)",
    )
    demo_observation_inland: Observation | None = None
    demo_observations: list[Observation] | None = Field(
        None,
        description="SYNTHETIC radar track for the demo, in order: chain each /assimilate on the "
        "previous result; the last one may have last_contact=true. Null if none",
    )
    demo_find: FieldFindRequest | None = Field(
        None,
        description="SYNTHETIC field report (position_source map_click) to prefill the "
        "'Report find' form and send to POST /finds in the demo; null if none",
    )


def _scenario_crew_schema(schema):
    optional = {"agency", "base_name", "base", "stage_radius_km"}
    schema["required"] = [name for name in schema.get("required", []) if name not in optional]


class ScenarioCrew(LatLon):
    model_config = ConfigDict(**OUTPUT_CONFIG, json_schema_extra=_scenario_crew_schema)

    id: str
    name: str
    synthetic: bool = True
    agency: Literal["VSAT", "police"] = "VSAT"
    base_name: str | None = None
    base: LatLon | None = None
    stage_radius_km: float = Field(40, gt=0)


class Airport(LatLon):
    name: str
    buffer_km: float


class ScenarioDefaults(BaseModel):
    n_particles: int
    sigma_km: float
    n_checkpoints: int
    target_level: float
    contour_levels: list[float]


class Scenarios(BaseModel):
    nights: list[ScenarioNight]
    crews: list[ScenarioCrew] = Field(description="Synthetic crews, pass to /plan")
    collector_origins: list[NamedPlace] = Field(default_factory=list, description="Deprecated; always empty")
    airport: Airport
    bounds: Bounds = Field(description="Area of interest; use for map fitBounds")
    defaults: ScenarioDefaults
    meta: Meta


# --- /layers/landcover -----------------------------------------------------------


class LegendItem(BaseModel):
    class_: LandcoverClass = Field(alias="class", serialization_alias="class")
    label: str
    color: str = Field(description="CSS hex color")
    clc_codes: list[int] = Field(description="CORINE Land Cover level-3 codes in this class")

    model_config = {"populate_by_name": True, "json_schema_serialization_defaults_required": True}


class LandcoverAlternative(BaseModel):
    type: Literal["wms"] = "wms"
    url: str
    layers: str


class LandcoverPoint(BaseModel):
    meta: Meta | None = None
    lat: float
    lon: float
    class_: LandcoverClass | None = Field(alias="class")
    clc_code: int | None = Field(None, description="Native CLC code when available")
    source_dataset: LandcoverDataset | None = None
    data_available: bool = Field(description="False for mock data or raster nodata")


class LandcoverLayer(BaseModel):
    type: Literal["wms", "xyz", "geojson"]
    url: str
    layers: str | None = Field(description="WMS layer name(s); null for xyz/geojson")
    attribution: str
    legend: list[LegendItem]
    opacity: float = Field(ge=0, le=1)
    placeholder: bool = Field(description="True while url is a placeholder, do not render tiles")
    source_dataset: LandcoverDataset | None = None
    resolution_m: float | None = Field(None, gt=0)
    alternatives: list[LandcoverAlternative] | None = None
    meta: Meta
