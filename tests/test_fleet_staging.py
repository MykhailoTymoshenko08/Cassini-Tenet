"""Forecast fleet staging on a small road network with known landing mass."""

import networkx as nx
import numpy as np
import pytest
from pydantic import ValidationError

from api.v1.schemas.plan import Crew, PlanRequest
from api.v1.services.model_adapter import ParticleSet
from api.v1.services.osm_routing import OsmRoutingService, RoadGraph
from api.v1.services.staging import stage_details
from core.config import load_params


def test_default_fleet_and_legacy_crew():
    crews = load_params()["scenario"]["crews"]
    assert len(crews) == 6
    assert [c["agency"] for c in crews].count("VSAT") == 3
    assert [c["agency"] for c in crews].count("police") == 3
    assert all(c["synthetic"] for c in crews)
    legacy = Crew(id="old", lat=54.5, lon=25)
    assert legacy.agency == "VSAT" and legacy.stage_radius_km == 40
    assert PlanRequest(simulation_id="example", crews=[legacy]).staging == "forecast"
    with pytest.raises(ValidationError):
        Crew(id="bad", lat=54.5, lon=25, agency="customs")


def test_reach_staging_respects_base_urban_slip_and_cache(monkeypatch):
    monkeypatch.setitem(load_params()["routing"], "urban_source", "osm")
    graph = nx.MultiDiGraph(crs="EPSG:4326")
    for node in range(10):
        graph.add_node(node, x=25 + node * 0.01, y=54.5, urban=node == 5)
    for node in range(9):
        for a, b in ((node, node + 1), (node + 1, node)):
            graph.add_edge(a, b, highway="tertiary", length=650, travel_time=180)
    graph.add_edge(7, 8, highway="motorway_link", length=650, travel_time=10)
    road = RoadGraph(graph)
    service = OsmRoutingService(graph=road)
    particles = ParticleSet(lon=np.full(20, 25.06), lat=np.full(20, 54.5))
    crews = [
        Crew(id="vsat", lat=54.5, lon=25, stage_radius_km=5),
        Crew(id="police", lat=54.5, lon=25.09, agency="police", stage_radius_km=5),
    ]
    first, _, stats = stage_details(
        service, road, particles, crews, reach_min=5, simulation_id="test"
    )
    second, _, again = stage_details(
        service, road, particles, crews, reach_min=5, simulation_id="test"
    )
    assert first == second and stats == again and len(service._staging_cache) == 1
    assert stats["coverage_reach_forecast"] >= stats["coverage_reach_stations"]
    assert stats["coverage_reach_forecast"] > stats["coverage_reach_stations"]
    for crew, place, detail in zip(crews, first, stats["positions"], strict=True):
        node, _ = road.snap(place.lon, place.lat)
        assert detail["from_base_km"] <= crew.stage_radius_km
        assert road.node_rank[node] >= 4 and not road.has_link[node]
        if crew.agency == "VSAT":
            assert not road.urban[node]


def test_stage_endpoint_cache_is_reused_by_plan(monkeypatch):
    import json
    from pathlib import Path
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from api.main import app
    from api.v1.services import planner, routing, staging
    from api.v1.store import store

    monkeypatch.setitem(load_params()["routing"], "urban_source", "osm")
    graph = nx.MultiDiGraph(crs="EPSG:4326")
    for node in range(4):
        graph.add_node(node, x=25 + node * 0.01, y=54.5)
    for node in range(3):
        for a, b in ((node, node + 1), (node + 1, node)):
            graph.add_edge(a, b, highway="tertiary", length=650, travel_time=180)
    service = OsmRoutingService(graph=RoadGraph(graph))
    monkeypatch.setattr(routing, "_service", lambda name: service)
    particles = ParticleSet(lon=np.full(10, 25.02), lat=np.full(10, 54.5))
    sim = SimpleNamespace(
        simulation_id="known",
        forecast=None,
        products=SimpleNamespace(particles=particles, contours_xy={0.8: object()}),
        result=SimpleNamespace(source="mock", synthetic=True),
    )
    monkeypatch.setattr(store, "get", lambda simulation_id: sim)
    template = json.loads(
        (Path(__file__).resolve().parents[1] / "contracts/examples/plan.response.json").read_text()
    )["body"]
    monkeypatch.setattr(
        planner, "plan", lambda *args: {**template, "_routing_mock": False, "_warnings": []}
    )
    calls = 0
    original = staging._choose

    def counted(*args):
        nonlocal calls
        calls += 1
        return original(*args)

    monkeypatch.setattr(staging, "_choose", counted)
    client = TestClient(app)
    crews = [
        {"id": "a", "lat": 54.5, "lon": 25},
        {"id": "b", "lat": 54.5, "lon": 25.03, "agency": "police"},
    ]
    payload = {"simulation_id": "known", "crews": crews}
    first = client.post("/api/v1/stage", json=payload)
    second = client.post("/api/v1/stage", json=payload)
    planned = client.post("/api/v1/plan", json=payload)
    assert first.status_code == second.status_code == planned.status_code == 200
    assert first.json()["staging_positions"] == second.json()["staging_positions"]
    assert planned.json()["staging_used"] == "forecast"
    assert calls == 1
