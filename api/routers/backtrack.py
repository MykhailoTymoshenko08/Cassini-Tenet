"""F4: back-trajectory to probable launch zones."""

from datetime import datetime

from fastapi import APIRouter, HTTPException

router = APIRouter(tags=["backtrack"])


@router.get("/backtrack")
def backtrack(lat: float, lon: float, time: datetime) -> dict:
    # -> {launch_density: GeoJSON, top_hotspots}
    raise HTTPException(501, "F4 not implemented")
