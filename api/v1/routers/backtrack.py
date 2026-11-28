from fastapi import APIRouter, Request

from api.v1.meta import make_meta
from api.v1.routers._common import NOT_IMPLEMENTED, check_in_aoi
from api.v1.schemas import BacktrackRequest, BacktrackResponse
from api.v1.services import backtracks
from api.v1.services.model_adapter import get_model_adapter

router = APIRouter(tags=["analytics"])


@router.post(
    "/backtrack",
    response_model=BacktrackResponse,
    responses=NOT_IMPLEMENTED,
    summary="Likely launch areas (mostly in Belarus) for a found cargo",
)
def backtrack(req: BacktrackRequest, request: Request) -> dict:
    f = req.find
    check_in_aoi(f.lat, f.lon, "find")
    adapter = get_model_adapter()
    seed = (
        req.seed
        if req.seed is not None
        else adapter.default_seed(
            "backtrack", f.lat, f.lon, f.time.isoformat() if f.time else f"night {f.night}"
        )
    )
    body, result = backtracks.run(adapter, f, req.n_particles, seed)
    body["meta"] = make_meta(request, source=result.source, synthetic=result.synthetic)
    return body
