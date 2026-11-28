from fastapi import APIRouter, Request

from api.v1.meta import make_meta
from api.v1.mocks.trajectories import default_seed
from api.v1.routers._common import NOT_FOUND, NOT_IMPLEMENTED
from api.v1.schemas import SimulateRequest, SimulationResponse
from api.v1.services.landcover import get_landcover_service, landcover_backend
from api.v1.services.model_adapter import get_model_adapter
from api.v1.services.products import build_products, simulation_body
from api.v1.store import StoredSimulation, make_id, store

router = APIRouter(tags=["simulation"])


@router.post(
    "/simulate",
    response_model=SimulationResponse,
    responses={**NOT_FOUND, **NOT_IMPLEMENTED},
    summary="Monte Carlo landing forecast for one night",
)
def simulate(req: SimulateRequest, request: Request) -> dict:
    seed = req.seed if req.seed is not None else default_seed(req.night.isoformat())
    result = get_model_adapter().simulate(req.night, req.n_particles, seed, req.params)
    pr = build_products(result)
    sid = make_id("simulate", req.night, req.n_particles, seed, req.params, result.source)
    store.put(StoredSimulation(sid, result, pr))
    lc = get_landcover_service()
    body = simulation_body(sid, result, pr, lc)
    source = "mock" if landcover_backend() == "corine" and lc.name == "mock" else result.source
    body["meta"] = make_meta(request, source=source, synthetic=result.synthetic)
    return body
