"""Context §5.3 (Mode 2): forecast conditioned on an observed crossing (radar / eyewitness)."""

from fastapi import APIRouter, Depends, Query

from api import schemas as s
from api.providers import Provider, get_provider

router = APIRouter(tags=["observe"])


@router.post("/observe", response_model=s.Forecast)
def observe(
    obs: s.ObservationIn,
    n_runs: int = Query(2000, ge=100, le=5000),
    max_cells: int = Query(5000, ge=100, le=20000),
    provider: Provider = Depends(get_provider),
) -> s.Forecast:
    return provider.observe(obs, n_runs, max_cells)
