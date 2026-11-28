"""Objects shared by every endpoint: meta, errors, small value types."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from api.v1.schemas.geojson import Lat, Lon

# provenance of a response:
# era5_backtest = trajectory model run live on ERA5 (past night), demo_cached = precomputed demo
# scenario from the same model, model = other real data (land-cover raster, OSM routing),
# mock = placeholder data, never present it as a forecast
Source = Literal["mock", "model", "era5_backtest", "demo_cached"]

# Response-only models: fields with defaults are still always sent, so OpenAPI marks them required
OUTPUT_CONFIG = ConfigDict(json_schema_serialization_defaults_required=True)


def _meta_schema(schema):
    schema["required"] = [name for name in schema.get("required", []) if name != "warnings"]


class Meta(BaseModel):
    model_config = ConfigDict(**OUTPUT_CONFIG, json_schema_extra=_meta_schema)

    warnings: list[str] | None = Field(
        None, description="Request-local fallback or staging notices"
    )

    request_id: str = Field(description="Echoed in the X-Request-ID response header")
    generated_at: datetime = Field(description="UTC, ISO 8601")
    source: Source = Field(
        description="'era5_backtest' = trajectory model on ERA5; 'demo_cached' = precomputed demo "
        "scenario from that model; 'model' = other real data (land cover, OSM routing); "
        "'mock' = placeholder data, never present it as a forecast"
    )
    api_version: Literal["1.0"] = "1.0"
    synthetic: bool = Field(
        description="True when built on fake inputs (synthetic radar observation or crews). "
        "The UI must show a 'synthetic' label."
    )


class ErrorInfo(BaseModel):
    model_config = OUTPUT_CONFIG

    code: str = Field(description="Stable machine-readable code, e.g. 'simulation_not_found'")
    message: str = Field(description="Human-readable, English")
    details: Any = Field(None, description="Optional extra data, e.g. validation error list")


class ErrorResponse(BaseModel):
    error: ErrorInfo


class LatLon(BaseModel):
    lat: Lat
    lon: Lon


class NamedPlace(LatLon):
    name: str


class Bounds(BaseModel):
    lon_min: float
    lon_max: float
    lat_min: float
    lat_max: float
