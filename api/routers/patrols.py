"""F2: patrol placement and routing."""

from datetime import date

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter(tags=["patrols"])


class Unit(BaseModel):
    id: str
    lat: float
    lon: float


class PatrolRequest(BaseModel):
    night: date
    units: list[Unit]
    helper_minutes: float | None = None


@router.post("/patrols")
def patrols(req: PatrolRequest) -> dict:
    # -> {positions, routes: GeoJSON, expected_coverage, baseline_coverage}
    raise HTTPException(501, "F2 not implemented")
