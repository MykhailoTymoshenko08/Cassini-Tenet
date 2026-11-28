from fastapi import APIRouter, Request

from api.v1.meta import make_meta
from api.v1.schemas import Scenarios
from api.v1.services.products import contour_levels
from core.config import load_params

router = APIRouter(tags=["reference"])


@router.get("/scenarios", response_model=Scenarios, summary="Preset demo data (synthetic crews)")
def scenarios(request: Request) -> dict:
    p = load_params()
    sc = p["scenario"]
    ap = p["airport"]
    return {
        "nights": [
            {
                **n,
                "demo_observation": sc.get("demo_observations", {}).get(n["night"]),
                "demo_find": sc.get("demo_finds", {}).get(n["night"]),
            }
            for n in p["demo_nights"]
        ],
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
