from fastapi import APIRouter, Request

from api.v1.errors import ApiError
from api.v1.meta import make_meta
from api.v1.routers._common import NOT_FOUND, NOT_IMPLEMENTED, check_in_aoi, check_in_night
from api.v1.schemas import AssimilateRequest, AssimilationResponse
from api.v1.services.landcover import get_landcover_service, landcover_warnings
from api.v1.services.model_adapter import get_model_adapter
from api.v1.services.products import build_products, simulation_body
from api.v1.store import StoredSimulation, make_id, store

router = APIRouter(tags=["simulation"])


@router.post(
    "/assimilate",
    response_model=AssimilationResponse,
    responses={**NOT_FOUND, **NOT_IMPLEMENTED},
    summary="Shrink the landing zone with a radar observation (particle filter)",
)
def assimilate(req: AssimilateRequest, request: Request) -> dict:
    prior = store.get(req.simulation_id)
    obs = req.observation
    check_in_aoi(obs.lat, obs.lon, "observation")
    check_in_night(obs.time, prior.result.night, "observation")
    if prior.result.kind != "forward":
        raise ApiError(422, "not_a_forward_simulation", "assimilate needs a /simulate result")
    result = get_model_adapter().assimilate(prior.result, obs)
    pr = build_products(result)
    sid = make_id("assimilate", req.simulation_id, obs.model_dump(mode="json"), result.source)
    store.put(StoredSimulation(sid, result, pr, forecast=prior.forecast or prior))
    before, after = prior.products.area_km2(0.8), pr.area_km2(0.8)
    lc = get_landcover_service()
    body = simulation_body(sid, result, pr, lc)
    body.update(
        parent_simulation_id=req.simulation_id,
        observation=obs.model_dump(mode="json"),
        before_after={
            "zone80_area_km2_before": round(before, 2),
            "zone80_area_km2_after": round(after, 2),
            "reduction_pct": round(100 * (before - after) / before, 1) if before > 0 else 0.0,
        },
        meta=make_meta(
            request, source=result.source, synthetic=result.synthetic,
            warnings=[*([result.params["warning"]] if result.params.get("warning") else []),
                      *landcover_warnings(lc)],
        ),  # fmt: skip
    )
    return body
