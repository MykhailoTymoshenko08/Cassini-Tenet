from fastapi import APIRouter, Request

from api.v1.errors import ApiError
from api.v1.meta import make_meta
from api.v1.routers._common import NOT_FOUND, NOT_IMPLEMENTED, check_in_aoi
from api.v1.schemas import PlanRequest, PlanResponse
from api.v1.services import planner
from api.v1.services.landcover import get_landcover_service
from api.v1.services.routing import Place, get_routing_service
from api.v1.store import store
from core.config import load_params

router = APIRouter(tags=["interception"])


@router.post(
    "/plan",
    response_model=PlanResponse,
    responses={**NOT_FOUND, **NOT_IMPLEMENTED},
    summary="Crew routes to the top sector, road checkpoints, KPIs",
)
def plan(req: PlanRequest, request: Request) -> dict:
    sim = store.get(req.simulation_id)
    ids = [c.id for c in req.crews]
    if len(set(ids)) != len(ids):
        raise ApiError(422, "duplicate_crew_id", "crew ids must be unique", {"ids": ids})
    for c in req.crews:
        check_in_aoi(c.lat, c.lon, f"crew {c.id}")
    if req.target_level not in sim.products.contours_xy:
        raise ApiError(422, "unknown_level", f"no contour at level {req.target_level}")
    origins = req.collector_origins
    if origins is None:
        origins_p = [Place(**o) for o in load_params()["scenario"]["collector_origins"]]
    else:
        origins_p = [Place(lon=o.lon, lat=o.lat, name=o.name) for o in origins]
    if not origins_p:
        raise ApiError(422, "no_collector_origins", "collector_origins must not be empty")
    crews = [Place(lon=c.lon, lat=c.lat, id=c.id) for c in req.crews]
    routing, lc = get_routing_service(), get_landcover_service()
    body = planner.plan(
        sim.products, req.target_level, crews, origins_p, req.n_checkpoints, routing, lc
    )
    mock = "mock" in (sim.result.source, routing.name, lc.name)
    synthetic = sim.result.synthetic or any(c.synthetic for c in req.crews)
    body["simulation_id"] = req.simulation_id
    body["meta"] = make_meta(request, source="mock" if mock else "model", synthetic=synthetic)
    return body
