from fastapi import APIRouter, Request

from api.v1.errors import ApiError
from api.v1.meta import make_meta
from api.v1.routers._common import NOT_FOUND, NOT_IMPLEMENTED, check_in_aoi, check_in_lithuania
from api.v1.schemas import PlanRequest, PlanResponse
from api.v1.services import geo, planner
from api.v1.services.landcover import get_landcover_service, landcover_warnings
from api.v1.services.routing import Place, get_routing_service
from api.v1.store import store
from core.config import load_params

router = APIRouter(tags=["interception"])


@router.post(
    "/plan",
    response_model=PlanResponse,
    responses={**NOT_FOUND, **NOT_IMPLEMENTED},
    summary="Crew routes to the top sector, road checkpoints, KPIs",
)
def plan(req: PlanRequest, request: Request) -> dict:
    sim = store.get(req.simulation_id)
    ids = [c.id for c in req.crews]
    if len(set(ids)) != len(ids):
        raise ApiError(422, "duplicate_crew_id", "crew ids must be unique", {"ids": ids})
    for c in req.crews:
        check_in_lithuania(c.lat, c.lon, f"crew {c.id}")
        check_in_aoi(c.lat, c.lon, f"crew {c.id}")
    if req.target_level not in sim.products.contours_xy:
        raise ApiError(422, "unknown_level", f"no contour at level {req.target_level}")
    origins = req.collector_origins
    if origins is None:
        origins_p = [Place(**o) for o in load_params()["scenario"]["collector_origins"]]
    else:
        origins_p = [Place(lon=o.lon, lat=o.lat, name=o.name) for o in origins]
    if not origins_p:
        raise ApiError(422, "no_collector_origins", "collector_origins must not be empty")
    for origin in origins_p:
        check_in_lithuania(origin.lat, origin.lon, f"collector origin {origin.name}")
    crews = [Place(lon=c.lon, lat=c.lat, id=c.id) for c in req.crews]
    routing, lc = get_routing_service(), get_landcover_service()
    routing = routing.for_request()
    staging_warnings = []
    staging_mode = "stations"
    if req.staging == "forecast":
        if routing.name == "osm":
            forecast = sim.forecast or sim
            crews, staging_warnings = routing.stage(forecast.products.particles, crews)
            staging_mode = "forecast"
        else:
            staging_warnings = [
                "Forecast staging unavailable without ready OSM routing; using stations"
            ]
    body = planner.plan(
        sim.products, req.target_level, crews, origins_p, req.n_checkpoints, routing, lc
    )
    # routes and checkpoints are only as real as the routing; land cover is reported as a warning
    mock = body.pop("_routing_mock") or "mock" in (sim.result.source, routing.name)
    warnings = [
        *getattr(routing, "warnings", ()), *staging_warnings, *body.pop("_warnings", []),
        *landcover_warnings(lc),
    ]  # fmt: skip
    synthetic = (
        sim.result.synthetic or any(c.synthetic for c in req.crews) or staging_mode == "forecast"
    )
    body["staging_positions"] = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": c.id,
                "geometry": {"type": "Point", "coordinates": geo.point_coords(c.lon, c.lat)},
                "properties": {
                    "crew_id": c.id,
                    "synthetic": original.synthetic or staging_mode == "forecast",
                    "mode": staging_mode,
                },
            }
            for c, original in zip(crews, req.crews, strict=True)
        ],
    }
    body["simulation_id"] = req.simulation_id
    body["meta"] = make_meta(
        request, source="mock" if mock else sim.result.source, synthetic=synthetic, warnings=warnings
    )
    return body
