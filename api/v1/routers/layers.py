from fastapi import APIRouter, Request

from api.v1.meta import make_meta
from api.v1.routers._common import NOT_IMPLEMENTED
from api.v1.schemas import LandcoverLayer
from api.v1.services.landcover import get_landcover_service

router = APIRouter(tags=["reference"])


@router.get(
    "/layers/landcover",
    response_model=LandcoverLayer,
    responses=NOT_IMPLEMENTED,
    summary="Land-cover map layer config and legend",
)
def landcover(request: Request) -> dict:
    lc = get_landcover_service()
    return {
        **lc.layer_config(),
        "meta": make_meta(
            request, source="mock" if lc.name == "mock" else "model", synthetic=False
        ),
    }
