"""F1 + F6: balloon landing heat-map and nightly risk index."""

from datetime import date

from fastapi import APIRouter, HTTPException

router = APIRouter(tags=["forecast"])


@router.get("/forecast")
def forecast(night: date, n_runs: int = 1000) -> dict:
    # -> {night, risk_index, grid: GeoJSON, params_used, wind_source}
    raise HTTPException(501, "F1/F6 not implemented")
