from datetime import date

from fastapi import APIRouter, Request

from api.v1.meta import make_meta
from api.v1.schemas import Scenarios
from api.v1.services.model_adapter import get_model_adapter
from api.v1.services.products import contour_levels
from core.config import load_params

router = APIRouter(tags=["reference"])


@router.get("/scenarios", response_model=Scenarios, summary="Preset demo data (synthetic crews)")
def scenarios(request: Request) -> dict:
    p = load_params()
    sc = p["scenario"]
    ap = p["airport"]
    adapter = get_model_adapter()

    def demo_track(night: str) -> list[dict] | None:
        # model backends serve the demo scenario's radar track; mock keeps its single contact
        if hasattr(adapter, "demo_observations"):
            track = adapter.demo_observations(date.fromisoformat(night))
            if track:
                return track
        one = sc.get("demo_observations", {}).get(night)
        return [one] if one else None

    nights = []
    for n in p["demo_nights"]:
        track = demo_track(n["night"])
        nights.append({
            **n,
            "demo_observation": track[0] if track else None,
            "demo_observation_inland": sc.get("demo_observations_inland", {}).get(n["night"]),
            "demo_observations": track,
            "demo_find": sc.get("demo_finds", {}).get(n["night"]),
        })  # fmt: skip
    return {
        "nights": nights,
        "crews": [{**c, "synthetic": True} for c in sc["crews"]],
        "collector_origins": sc["collector_origins"],
        "airport": {k: ap[k] for k in ("name", "lat", "lon", "buffer_km")},
        "bounds": p["aoi"],
        "defaults": {
            "n_particles": p["balloon"]["n_runs_ui"],
            "sigma_km": p["assimilation"]["sigma_horizontal_km"],
            "n_checkpoints": 3,
            "target_level": 0.8,
            "contour_levels": contour_levels(),
        },
        "meta": make_meta(request, source="mock", synthetic=True),
    }
