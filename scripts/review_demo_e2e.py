"""Offline real-routing/CORINE acceptance demo and cold/warm/cache measurements.

Run with CASINNI_PARAMS pointing to existing graph/raster assets:
    uv run python scripts/review_demo_e2e.py --out out/review_fixes
No downloads or graph/raster writes. Creates new output files only.
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path


def run(output: Path):
    os.environ["ROUTING_BACKEND"] = "osm"
    os.environ["LANDCOVER_BACKEND"] = "corine"
    os.environ["MODEL_BACKEND"] = "mock"
    output.mkdir(parents=True, exist_ok=False)
    from fastapi.testclient import TestClient
    from shapely.geometry import Point, shape

    from api.main import app
    from api.v1.services import geo
    from api.v1.services.planner import sectors
    from api.v1.services.routing import Place, get_routing_service
    from api.v1.store import store
    from core.borders import covers_geometry
    from core.config import load_params

    timings = {}
    responses = {}
    started = time.perf_counter()
    with TestClient(app) as client:

        def post(name, body, label=None):
            label = label or name
            start = time.perf_counter()
            response = client.post("/api/v1/" + name, json=body)
            timings[label] = round(time.perf_counter() - start, 4)
            assert response.status_code == 200, response.text
            result = response.json()
            responses[label] = result
            return result

        scenarios = client.get("/api/v1/scenarios").json()
        observation = next(n for n in scenarios["nights"] if n["night"] == "2025-10-04")[
            "demo_observation"
        ]
        prior = post("simulate", {"night": "2025-10-04"})
        after = post(
            "assimilate", {"simulation_id": prior["simulation_id"], "observation": observation}
        )
        body = {"simulation_id": after["simulation_id"], "crews": scenarios["crews"]}
        cold_status = client.get("/api/v1/health").json()["routing_status"]
        cold = post("plan", body, "plan_cold")
        print(
            f"Cold plan {timings['plan_cold']:.4f}s; routing status={cold_status}; warnings={cold['meta'].get('warnings')}",
            flush=True,
        )
        service = get_routing_service()
        deadline = time.monotonic() + 240
        while service.status == "loading" and time.monotonic() < deadline:
            time.sleep(0.1)
        assert service.status == "ready", "Existing road graph did not become ready"
        timings["routing_ready_from_start"] = round(time.perf_counter() - started, 4)
        modes = {}
        products = store.get(after["simulation_id"]).products
        zone = geo.geom_to_metric(
            shape(
                next(f for f in after["contours"]["features"] if f["properties"]["level"] == 0.8)[
                    "geometry"
                ]
            )
        )
        for mode in ("stations", "forecast"):
            result = post("plan", {**body, "staging": mode}, "plan_" + mode + "_warm")
            cached = post("plan", {**body, "staging": mode}, "plan_" + mode + "_cached")
            assert cached["kpi"] == result["kpi"]
            checkpoints = result["checkpoints"]["features"]
            staffed = {
                f["properties"]["checkpoint_rank"]
                for f in result["routes"]["features"]
                if f["properties"]["role"] == "to_checkpoint"
            }
            assert staffed == {f["properties"]["rank"] for f in checkpoints}
            assert (
                len(checkpoints)
                == result["kpi"]["staffed_checkpoints"]
                <= len(scenarios["crews"]) - 1
            )
            if result["kpi"]["sealed"]:
                assert result["kpi"]["leak_share_strict"] == 0
                assert (
                    result["kpi"]["staffed_checkpoints"]
                    >= result["kpi"]["checkpoints_needed_to_seal"]
                )
            assert all(covers_geometry(shape(f["geometry"])) for f in result["routes"]["features"])
            placements = []
            graph = service.ready_graph()
            for feature in checkpoints:
                lon, lat = feature["geometry"]["coordinates"]
                node, _ = graph.snap(lon, lat)
                distance = zone.distance(Point(*geo.xy(lon, lat))) / 1000
                radius = (
                    feature["properties"]["ring_km"]
                    or load_params()["routing"]["checkpoint_max_dist_km"]
                )
                assert distance <= radius + 0.002
                assert (
                    not graph.urban[node] and not graph.has_link[node] and graph.in_lithuania[node]
                )
                placements.append(
                    {
                        **feature["properties"],
                        "coordinates": [lon, lat],
                        "distance_to_zone_km": round(distance, 3),
                    }
                )
            modes[mode] = {
                "kpi": result["kpi"],
                "checkpoints": placements,
                "staging_positions": result["staging_positions"],
                "meta": result["meta"],
            }
        backtrack = post("backtrack", {"find": {k: observation[k] for k in ("lat", "lon", "time")}})
        validation = post("validate", {"simulation_id": prior["simulation_id"]})
        origins = [Place(**origin) for origin in load_params()["scenario"]["collector_origins"]]
        rings = {}
        for level in (0.8, 0.5):
            checkpoints = service.checkpoints(
                products.contours_ll[level], origins, 3, density=sectors(products)
            )
            rings[str(level)] = {
                "cut_sizes": checkpoints.cut_sizes_by_ring,
                "chosen_ring_km": checkpoints.checkpoints[0].ring_km
                if checkpoints.checkpoints
                else None,
                "needed": checkpoints.checkpoints_needed_to_seal,
            }
        result = {
            "timings_s": timings,
            "cold_routing_status": cold_status,
            "cold_meta": cold["meta"],
            "before_after": after["before_after"],
            "modes": modes,
            "rings": rings,
            "landcover_summary": after["landcover_summary"],
            "backtrack_share_in_belarus": backtrack["share_in_belarus"],
            "scored": validation["scored"],
            "district_lift": validation["district_lift"],
        }
        features = []
        for label, response in responses.items():
            for layer, value in response.items():
                if isinstance(value, dict) and value.get("type") in (
                    "FeatureCollection",
                    "Feature",
                ):
                    for feature in value.get("features", [value]):
                        features.append(
                            {
                                **feature,
                                "id": f"{label}:{layer}:{feature['id']}",
                                "properties": {
                                    **feature["properties"],
                                    "review_step": label,
                                    "review_layer": layer,
                                },
                            }
                        )
        (output / "review_demo_e2e.geojson").write_text(
            json.dumps(
                {"type": "FeatureCollection", "features": features, "review": result},
                ensure_ascii=False,
            )
        )
        (output / "results.json").write_text(json.dumps(result, indent=2, ensure_ascii=False))
        (output / "review_demo_e2e.md").write_text(
            "# Routing review follow-up demo\n\n```json\n"
            + json.dumps(result, indent=2, ensure_ascii=False)
            + "\n```\n"
        )
        print(json.dumps(result, indent=2, ensure_ascii=False))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("out/review_fixes"))
    run(parser.parse_args().out)
