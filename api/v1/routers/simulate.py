from fastapi import APIRouter, Request

from api.v1.meta import make_meta
from api.v1.routers._common import NOT_FOUND, NOT_IMPLEMENTED
from api.v1.schemas import SimulateRequest, SimulationResponse
from api.v1.services.field_finds import launch_prior
from api.v1.services.landcover import get_landcover_service, landcover_warnings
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
    adapter = get_model_adapter()
    seed = (
        req.seed
        if req.seed is not None
        else adapter.default_seed("simulate", req.night.isoformat())
    )
    params = dict(req.params)
    prior = launch_prior()  # None unless config model.use_launch_prior (default false)
    if prior is not None and "launch_prior" not in params:
        params["launch_prior"] = prior  # available to the model; the mock ignores it
    result = adapter.simulate(req.night, req.n_particles, seed, params)
    pr = build_products(result)
    sid = make_id("simulate", req.night, req.n_particles, seed, params, result.source)
    store.put(StoredSimulation(sid, result, pr))
    lc = get_landcover_service()
    body = simulation_body(sid, result, pr, lc)
    body["meta"] = make_meta(
        request, source=result.source, synthetic=result.synthetic, warnings=landcover_warnings(lc)
    )
    return body
