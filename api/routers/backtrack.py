"""Context §5.8 (Mode 3): back-trajectory from a find to probable launch zones."""

from datetime import datetime

from fastapi import APIRouter, Depends, Query

from api import schemas as s
from api.providers import Provider, get_provider

router = APIRouter(tags=["backtrack"])


@router.get("/backtrack", response_model=s.Backtrack)
def backtrack(
    lat: float = Query(ge=-90, le=90),
    lon: float = Query(ge=-180, le=180),
    time: datetime = Query(description="Time of the find, ISO 8601"),
    max_cells: int = Query(3000, ge=100, le=20000),
    provider: Provider = Depends(get_provider),
) -> s.Backtrack:
    return provider.backtrack(lat, lon, time, max_cells)
