"""Small helpers shared by the routers."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from api.v1.errors import ApiError
from api.v1.schemas import ErrorResponse
from core.config import load_params

NOT_FOUND = {404: {"model": ErrorResponse, "description": "Unknown simulation_id or night"}}
FINDS_INVALID = {
    503: {"model": ErrorResponse, "description": "finds.csv has wrong columns or values"}
}
NOT_IMPLEMENTED = {501: {"model": ErrorResponse, "description": "Backend not implemented yet"}}


def check_in_aoi(lat: float, lon: float, what: str) -> None:
    a = load_params()["aoi"]
    if not (a["lon_min"] <= lon <= a["lon_max"] and a["lat_min"] <= lat <= a["lat_max"]):
        raise ApiError(
            422, "outside_aoi", f"{what} is outside the area of interest",
            {"lat": lat, "lon": lon, "aoi": a},
        )  # fmt: skip


def check_in_lithuania(lat: float, lon: float, what: str) -> None:
    from core.borders import inside_lithuania

    if not bool(inside_lithuania(lon, lat)):
        raise ApiError(
            422,
            "outside_lithuania",
            f"{what} is outside Lithuania (+100 m)",
            {"lat": lat, "lon": lon},
        )


def check_in_night(t: datetime, night, what: str) -> None:
    """Accept times from noon of the night's date to noon of the next day (local)."""
    tz = ZoneInfo(load_params()["timezone"])
    start = datetime.combine(night, time(12), tz)
    end = start + timedelta(days=1)
    if not start <= t <= end:
        raise ApiError(
            422, "outside_night", f"{what} time is not within night {night}",
            {"time": t.isoformat(), "from": start.isoformat(), "to": end.isoformat()},
        )  # fmt: skip
