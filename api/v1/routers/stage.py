"""Pre-contact fleet staging from the parent forecast."""

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from api.v1.errors import ApiError
from api.v1.meta import make_meta
from api.v1.routers._common import check_in_aoi, check_in_lithuania
from api.v1.schemas.common import Meta
from api.v1.schemas.plan import Crew
from api.v1.services.routing import get_routing_service
from api.v1.services.staging import stage_details
from api.v1.store import store
from core.config import load_params

router = APIRouter(tags=["interception"])


class StageRequest(BaseModel):
    simulation_id: str
    crews: list[Crew] | None = Field(None, min_length=1, max_length=50)
    reach_min: float | None = Field(None, gt=0)


class StageKpi(BaseModel):
    coverage_reach_stations: float
    coverage_reach_forecast: float
    mean_eta_min_stations: float
    mean_eta_min_forecast: float
    reach_min: float


class StagePosition(BaseModel):
    crew_id: str
    lat: float
    lon: float
    from_base_km: float
    drive_from_base_min: float | None
    marginal_share: float


class StageResponse(BaseModel):
    meta: Meta
    staging_positions: list[StagePosition]
    kpi: StageKpi


@router.post("/stage", response_model=StageResponse, summary="Stage crews before radar contact")
def stage(req: StageRequest, request: Request):
    sim = store.get(req.simulation_id)
    crews = (
        req.crews
        if req.crews is not None
        else [Crew.model_validate(c) for c in load_params()["scenario"]["crews"]]
    )
    if len({c.id for c in crews}) != len(crews):
        raise ApiError(422, "duplicate_crew_id", "crew ids must be unique")
    for crew in crews:
        check_in_lithuania(crew.lat, crew.lon, f"crew {crew.id}")
        check_in_aoi(crew.lat, crew.lon, f"crew {crew.id}")
    routing = get_routing_service().for_request()
    if routing.name != "osm":
        raise ApiError(422, "staging_unavailable", "OSM routing is not ready")
    forecast = sim.forecast or sim
    _, warnings, stats = stage_details(
        routing,
        routing.ready_graph(),
        forecast.products.particles,
        crews,
        req.reach_min,
        forecast.simulation_id,
    )
    return {
        "meta": make_meta(request, source=sim.result.source, synthetic=True, warnings=warnings),
        "staging_positions": stats["positions"],
        "kpi": {k: v for k, v in stats.items() if k != "positions"},
    }
