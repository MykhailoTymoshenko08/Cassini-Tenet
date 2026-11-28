"""F1 + F6: balloon landing heat-map and nightly risk index."""

from datetime import date

from fastapi import APIRouter, Depends, Query

from api import schemas as s
from api.providers import Provider, get_provider

router = APIRouter(tags=["forecast"])


@router.get("/forecast", response_model=s.Forecast)
def forecast(
    night: date,
    n_runs: int = Query(1000, ge=100, le=5000),
    max_cells: int = Query(5000, ge=100, le=20000),
    provider: Provider = Depends(get_provider),
) -> s.Forecast:
    return provider.forecast(night, n_runs, max_cells)
