"""F5: drone touchdown hotspot scoring."""

from datetime import date

from fastapi import APIRouter, HTTPException

router = APIRouter(tags=["drones"])


@router.get("/drones")
def drones(night: date) -> dict:
    # -> {hotspots: GeoJSON, drone_risk, weights}
    raise HTTPException(501, "F5 not implemented")
