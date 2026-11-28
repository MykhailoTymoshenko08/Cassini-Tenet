"""F5: drone touchdown hotspot scoring."""

from datetime import date

from fastapi import APIRouter, Depends, Query

from api import schemas as s
from api.providers import Provider, get_provider

router = APIRouter(tags=["drones"])


@router.get("/drones", response_model=s.DroneHotspots)
def drones(
    night: date,
    max_cells: int = Query(3000, ge=100, le=20000),
    provider: Provider = Depends(get_provider),
) -> s.DroneHotspots:
    return provider.drones(night, max_cells)
