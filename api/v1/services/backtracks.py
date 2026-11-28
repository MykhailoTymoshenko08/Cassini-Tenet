"""POST /backtrack body, shared by the /backtrack router and field reports (POST /finds)."""

from __future__ import annotations

from api.v1.mocks.borders import in_belarus
from api.v1.schemas import BacktrackFind, Find
from api.v1.services import planner
from api.v1.services.model_adapter import ModelAdapter, SimulationResult
from api.v1.services.products import build_products, contours_fc, launch_points_fc


def run(
    adapter: ModelAdapter, find: Find | BacktrackFind, n_particles: int, seed: int
) -> tuple[dict, SimulationResult]:
    """(body without `meta`, adapter result). Raises whatever the adapter raises."""
    result = adapter.backtrack(find, n_particles, seed)
    pr = build_products(result)
    ps = pr.particles
    body = {
        "find": find.model_dump(mode="json"),
        "launch_contours": contours_fc(pr),
        "launch_points": launch_points_fc(ps, result.seed),
        "top_hotspots": planner.hotspots(pr),
        "share_in_belarus": round(float(ps.weight @ in_belarus(ps.lon, ps.lat)), 4),
    }
    return body, result
