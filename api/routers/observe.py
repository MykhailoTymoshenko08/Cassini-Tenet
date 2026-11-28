"""F7: re-weight forecast on an observed crossing."""

from datetime import date, datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter(tags=["observe"])


class Observation(BaseModel):
    night: date
    lat: float
    lon: float
    time: datetime
    radius_km: float = 10


@router.post("/observe")
def observe(obs: Observation) -> dict:
    # -> updated forecast grid
    raise HTTPException(501, "F7 not implemented")
