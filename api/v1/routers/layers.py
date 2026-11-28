from fastapi import APIRouter, Path, Query, Request, Response

from api.v1.meta import make_meta
from api.v1.routers._common import NOT_IMPLEMENTED
from api.v1.schemas import LandcoverLayer
from api.v1.schemas.reference import LandcoverPoint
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
    config = lc.layer_config()
    if config["type"] == "xyz" and config["url"].startswith("/"):
        config["url"] = str(request.url_for("landcover_tile", z="{z}", x="{x}", y="{y}"))
    return {
        **config,
        "meta": make_meta(
            request, source="mock" if lc.name == "mock" else "model", synthetic=False
        ),
    }


@router.get(
    "/tiles/landcover/{z}/{x}/{y}.png",
    response_class=Response,
    responses={200: {"content": {"image/png": {}}}},
    summary="Offline land-cover XYZ tile (zoom 7–14)",
)
def landcover_tile(z: int = Path(ge=7, le=14), x: int = Path(ge=0), y: int = Path(ge=0)):
    from api.v1.errors import ApiError

    if x >= 2**z or y >= 2**z:
        raise ApiError(422, "invalid_tile", "XYZ coordinates must be smaller than 2**z")
    return Response(
        get_landcover_service().tile(z, x, y),
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@router.get(
    "/landcover/point",
    response_model=LandcoverPoint,
    summary="Land-cover class at a longitude/latitude point",
)
def landcover_point(
    request: Request, lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180)
):
    service = get_landcover_service()
    result = service.point(lon, lat)
    result["meta"] = make_meta(
        request, source="mock" if service.request_source == "mock" else "model", synthetic=False
    )
    return result
