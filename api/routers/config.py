"""Static app configuration for the frontend (AOI, defaults, stations)."""

from datetime import date

from fastapi import APIRouter

from api import schemas as s
from core.config import load_params

router = APIRouter(tags=["config"])


@router.get("/config", response_model=s.AppConfig)
def config() -> s.AppConfig:
    p = load_params()
    ip = p["interception"]
    return s.AppConfig(
        aoi=s.BBox(**p["aoi"]),
        timezone=p["timezone"],
        balloon_cell_km=p["grid"]["balloon_cell_km"],
        drone_cell_m=p["grid"]["drone_cell_m"],
        demo_nights=[date.fromisoformat(d) for d in p["demo_nights"]],
        defaults=s.Defaults(
            n_runs=p["balloon"]["n_runs_ui"],
            n_patrols=ip["n_patrols"],
            helper_time_min=tuple(ip["helper_time_min"]),
            observe_radius_km=ip["observe_radius_km"],
        ),
        stations=s.FeatureCollection(
            features=[
                s.Feature(
                    id=st["id"],
                    geometry=s.Point(coordinates=(st["lon"], st["lat"])),
                    properties=s.StationProps(id=st["id"], name=st["name"]),
                )
                for st in ip["stations"]
            ]
        ),
    )
