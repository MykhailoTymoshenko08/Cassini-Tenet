"""Context §5.6–5.7 (Mode 2): patrol placement and routing."""

from fastapi import APIRouter, Depends, HTTPException

from api import schemas as s
from api.providers import Provider, get_provider

router = APIRouter(tags=["patrols"])


@router.post("/patrols", response_model=s.PatrolPlan)
def patrols(req: s.PatrolRequest, provider: Provider = Depends(get_provider)) -> s.PatrolPlan:
    if req.units is not None and not req.units:
        raise HTTPException(422, "units must be non-empty when given")
    if req.helper_time_min and req.helper_time_min[0] >= req.helper_time_min[1]:
        raise HTTPException(422, "helper_time_min must be [lo, hi] with lo < hi")
    return provider.patrols(req)
