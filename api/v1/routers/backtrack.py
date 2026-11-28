from fastapi import APIRouter, Request

from api.v1.meta import make_meta
from api.v1.mocks.borders import in_belarus
from api.v1.routers._common import NOT_IMPLEMENTED, check_in_aoi
from api.v1.schemas import BacktrackRequest, BacktrackResponse
from api.v1.services import planner
from api.v1.services.model_adapter import get_model_adapter
from api.v1.services.products import build_products, contours_fc, launch_points_fc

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
        else adapter.default_seed("backtrack", f.lat, f.lon, f.time.isoformat())
    )
    result = adapter.backtrack(f, req.n_particles, seed)
    pr = build_products(result)
    ps = pr.particles
    return {
        "find": f.model_dump(mode="json"),
        "launch_contours": contours_fc(pr),
        "launch_points": launch_points_fc(ps, result.seed),
        "top_hotspots": planner.hotspots(pr),
        "share_in_belarus": round(float(ps.weight @ in_belarus(ps.lon, ps.lat)), 4),
        "meta": make_meta(request, source=result.source, synthetic=result.synthetic),
    }
