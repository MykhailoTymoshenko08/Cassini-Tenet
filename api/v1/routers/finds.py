from datetime import date

from fastapi import APIRouter, Query, Request

from api.v1.meta import make_meta
from api.v1.routers._common import FINDS_INVALID, NOT_FOUND
from api.v1.schemas import FindsResponse, ValidateRequest, ValidationResponse
from api.v1.services import finds as fsvc
from api.v1.store import store
from core.history.finds import load_finds

router = APIRouter(tags=["analytics"])


@router.get(
    "/finds",
    response_model=FindsResponse,
    responses=FINDS_INVALID,
    summary="Historical finds as GeoJSON (mock geocoding)",
)
def finds(
    request: Request,
    night: date | None = Query(None, description="Only finds with this night_of"),
    type: str | None = Query(None, description="Only this type (case-insensitive)"),
) -> dict:
    rows = load_finds()
    if night is not None:
        rows = [f for f in rows if f.night_of == night]
    if type is not None:
        rows = [f for f in rows if (f.type or "").lower() == type.lower()]
    return {
        "type": "FeatureCollection",
        "features": fsvc.finds_fc(rows),
        "meta": make_meta(request, source="mock", synthetic=False),
    }


@router.post(
    "/validate",
    response_model=ValidationResponse,
    responses={**NOT_FOUND, **FINDS_INVALID},
    summary="Hit rate of a simulation against that night's finds",
)
def validate(req: ValidateRequest, request: Request) -> dict:
    sim = store.get(req.simulation_id)
    night = sim.result.night
    rows = [f for f in load_finds() if f.night_of == night]
    body = fsvc.validate(sim.products, rows, req.types)
    body.update(
        simulation_id=req.simulation_id,
        night=night.isoformat(),
        meta=make_meta(request, source="mock", synthetic=sim.result.synthetic),
    )
    return body
