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
        **traced_counts(result, ps),
    }
    return body, result


def traced_counts(result: SimulationResult, ps) -> dict:
    """all backward tracks vs the ones kept: the model keeps only belarus endpoints (params carry
    the totals); the mock keeps every track, so its share is over all of them."""
    p = result.params or {}
    if "n_back" in p and "share_in_belarus_all" in p:
        return {"n_traced": int(p["n_back"]), "n_launch_points": len(ps),
                "share_in_belarus_all": round(float(p["share_in_belarus_all"]), 4)}
    share = float(ps.weight @ in_belarus(ps.lon, ps.lat))
    return {"n_traced": len(ps), "n_launch_points": len(ps), "share_in_belarus_all": round(share, 4)}
