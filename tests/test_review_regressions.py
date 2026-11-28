"""Regression proofs for the independent routing and land-cover review."""

import pytest

from api.main import app
from api.v1.schemas.reference import LandcoverLayer
from core.config import ROOT


def test_landcover_additions_are_optional_without_weakening_existing_fields():
    schema = app.openapi()["components"]["schemas"]["LandcoverLayer"]
    assert "layers" in schema["required"]
    for name in ("source_dataset", "resolution_m", "alternatives"):
        assert name not in schema["required"]
        assert LandcoverLayer.model_fields[name].default is None


def test_rev3_documents_response_value_narrowing_for_readers():
    row = next(
        line
        for line in (ROOT / "docs/CONTRACTS.md").read_text().splitlines()
        if "| 1.0 rev 3 |" in line
    )
    assert (
        "narrowing of response values (null removed, strings → enums); compatible for readers"
        in row.lower()
    )


def test_merged_parallel_roads_credit_only_returned_node(monkeypatch):
    import networkx as nx
    import numpy as np

    from api.v1.services import geo
    from api.v1.services.osm_routing import OsmRoutingService, RoadGraph, _Paths
    from core.config import load_params

    monkeypatch.setitem(load_params()["routing"], "urban_source", "osm")
    graph = nx.MultiDiGraph(crs="EPSG:4326")
    for node, (x, y) in enumerate(
        [
            (500000, 6000000),
            (500050, 6000000),
            (500000, 5999000),
            (500050, 5999000),
            (500000, 6004000),
            (500050, 6004000),
        ]
    ):
        lon, lat = geo.lonlat(x, y)
        graph.add_node(node, x=float(lon), y=float(lat), urban=False)
    for u, v in ((4, 0), (0, 2), (5, 1), (1, 3)):
        graph.add_edge(u, v, highway="tertiary", length=1000, travel_time=60)
    road = RoadGraph(graph)
    service = OsmRoutingService(graph=road)
    paths = _Paths(
        origins=[4, 5],
        targets=[2, 3],
        pairs=[(0, 0), (1, 1)],
        weights=[0.5, 0.5],
        nodes=[[4, 0, 2], [5, 1, 3]],
        seconds=[120, 120],
    )
    plan = service._greedy(
        road,
        np.array([1000, 1000, 0, 0, 5000, 5000]),
        paths,
        1,
        10800,
        load_params()["routing"]["checkpoints"],
    )
    assert len(plan.checkpoints) == 1
    assert plan.coverage == 0.5
    assert plan.checkpoints[0].covers_share == 0.5
    assert plan.leak_share == 0.5


def test_exact_cut_returns_only_most_used_staffed_nodes(monkeypatch):
    import networkx as nx

    from api.v1.services.osm_routing import OsmRoutingService, RoadGraph, _Paths
    from core.config import load_params

    monkeypatch.setitem(load_params()["routing"], "urban_source", "osm")
    graph = nx.MultiDiGraph(crs="EPSG:4326")
    for node in range(6):
        graph.add_node(node, x=25 + node * 0.001, y=54.5)
    for u, v in ((0, 2), (2, 4), (1, 3), (3, 5)):
        graph.add_edge(u, v, highway="tertiary", length=100, travel_time=60)
    road = RoadGraph(graph)
    service = OsmRoutingService(graph=road)
    paths = _Paths(
        origins=[0, 1],
        targets=[4, 5],
        pairs=[(0, 0), (1, 1)],
        weights=[0.25, 0.75],
        nodes=[[0, 2, 4], [1, 3, 5]],
        seconds=[120, 120],
    )
    one = service._plan_from_cut(road, [2, 3], paths, 10800, k=1)
    assert len(one.checkpoints) == 1
    assert one.checkpoints[0].lon == road.lon[3]
    assert one.coverage == 0.75 and one.leak_share == 0.25
    assert one.leak_share_fast == 0.25
    assert one.sealed is False and one.checkpoints_needed_to_seal == 2
    two = service._plan_from_cut(road, [2, 3], paths, 10800, k=2)
    assert two.sealed is True and two.leak_share == 0
    assert sum(cp.covers_share for cp in two.checkpoints) == 1


@pytest.mark.mock_only
def test_plan_caps_checkpoints_at_crews_remaining_after_cargo():
    from fastapi.testclient import TestClient

    client = TestClient(app)
    sim = client.post("/api/v1/simulate", json={"night": "2025-10-04", "n_particles": 100}).json()
    crews = client.get("/api/v1/scenarios").json()["crews"][:2]
    response = client.post(
        "/api/v1/plan",
        json={"simulation_id": sim["simulation_id"], "crews": crews, "n_checkpoints": 6},
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body["checkpoints"]["features"]) == 1
    assert body["kpi"]["staffed_checkpoints"] == 1
    assert {f["properties"]["checkpoint_rank"] for f in body["routes"]["features"]} == {None, 1}


def test_shared_checkpoint_filter_excludes_urban_links_foreign_and_distant_nodes():
    from types import SimpleNamespace

    import numpy as np

    from api.v1.services.osm_routing import OsmRoutingService

    graph = SimpleNamespace(
        in_lithuania=np.array([True, True, True, False, True, True]),
        urban=np.array([False, True, False, False, False, False]),
        has_link=np.array([False, False, True, False, False, False]),
    )
    distance = np.array([1000, 1000, 1000, 1000, 3000.01, 0])
    assert OsmRoutingService._candidate_mask(graph, distance, 3).tolist() == [
        True,
        False,
        False,
        False,
        False,
        False,
    ]
    assert OsmRoutingService._candidate_mask(graph, distance, 4)[4]


def test_ring_search_chooses_smallest_cut_then_narrowest_radius(monkeypatch):
    from types import SimpleNamespace

    import numpy as np

    from api.v1.services.osm_routing import OsmRoutingService

    service = OsmRoutingService.__new__(OsmRoutingService)
    import threading
    from collections import OrderedDict

    service._lock = threading.Lock()
    service._cut_cache = OrderedDict()
    graph = SimpleNamespace(
        urban=np.zeros(4, bool), has_link=np.zeros(4, bool), in_lithuania=np.ones(4, bool)
    )
    sizes = {2000: [1, 2, 3], 4000: [1, 2], 6000: [1, 2], 8000: [1, 2, 3]}
    monkeypatch.setattr(
        service, "_min_cut", lambda rg, distance, radius, allowed, origins=(): sizes[radius]
    )
    cut, radius, counts = service._narrowest_cut(
        graph, np.array([0.0, 100.0, 200.0, 300.0]), [8, 6, 4, 2]
    )
    assert cut == [1, 2] and radius == 4
    assert counts == {2: 3, 4: 2, 6: 2, 8: 3}


def test_min_cut_cannot_select_protected_urban_node(monkeypatch):
    import networkx as nx
    import numpy as np

    from api.v1.services.osm_routing import OsmRoutingService, RoadGraph

    graph = nx.MultiDiGraph(crs="EPSG:4326")
    for i in range(4):
        graph.add_node(i, x=25 + i * 0.001, y=54.5, urban=i == 1)
    for i in range(3):
        graph.add_edge(i, i + 1, highway="tertiary", length=100, travel_time=10)
    road = RoadGraph(graph)
    distances = np.array([0.0, 100.0, 200.0, 3000.0])
    allowed = OsmRoutingService._candidate_mask(road, distances, 1)
    assert OsmRoutingService._min_cut(road, distances, 1000, allowed) == [2]


def test_plan_rejects_foreign_crews_and_ignores_legacy_origins():
    from fastapi.testclient import TestClient

    client = TestClient(app)
    sim = client.post("/api/v1/simulate", json={"night": "2025-10-04", "n_particles": 100}).json()
    crews = client.get("/api/v1/scenarios").json()["crews"]
    response = client.post(
        "/api/v1/plan",
        json={"simulation_id": sim["simulation_id"], "crews": [{"id": "BY", "lat": 53.7, "lon": 27.3}]},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "outside_lithuania"
    legacy = client.post(
        "/api/v1/plan",
        json={"simulation_id": sim["simulation_id"], "crews": crews,
              "collector_origins": [{"name": "BY", "lat": 53.7, "lon": 27.3}]},
    )
    assert legacy.status_code == 200
    assert legacy.json()["collector_eta_min"] is None


def test_connector_resnaps_around_foreign_notch(monkeypatch):
    import networkx as nx
    from shapely.geometry import Polygon

    from api.v1.services import osm_routing
    from api.v1.services.osm_routing import RoadGraph

    # A concave LT test polygon: nearest node lies across an excluded notch;
    # a farther node has a visible connector within the left arm.
    border = Polygon([(0, 0), (4, 0), (4, 4), (3, 4), (3, 1), (1, 1), (1, 4), (0, 4)])
    graph = nx.MultiDiGraph(crs="EPSG:4326")
    graph.add_node(1, x=3.1, y=3.0)
    graph.add_node(2, x=0.9, y=0.1)
    road = RoadGraph(graph)
    road.in_lithuania[:] = True
    monkeypatch.setattr(osm_routing, "inside_lithuania", lambda lon, lat: True)
    monkeypatch.setattr(osm_routing, "covers_geometry", border.covers)
    index, _ = road.snap_visible(0.9, 3.0)
    assert index == road.idx[2]


@pytest.mark.mock_only
def test_requests_never_wait_for_loading_or_warmup(monkeypatch, tmp_path):
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    import networkx as nx
    from fastapi.testclient import TestClient

    from api.v1.services import osm_routing, routing
    from api.v1.services.osm_routing import OsmRoutingService, RoadGraph
    from core.config import load_params

    monkeypatch.setitem(load_params()["routing"], "urban_source", "osm")
    graph = nx.MultiDiGraph(crs="EPSG:4326")
    graph.add_node(1, x=25, y=54.5)
    road = RoadGraph(graph)
    entered, release, warmed = threading.Event(), threading.Event(), threading.Event()
    path = tmp_path / "graph.pkl"
    path.touch()

    def load(path):
        entered.set()
        assert release.wait(5)
        return road

    service = OsmRoutingService(path=path)
    monkeypatch.setattr(osm_routing, "load_graph", load)
    monkeypatch.setattr(service, "_warm_up", lambda graph: warmed.set())
    monkeypatch.setenv("ROUTING_BACKEND", "osm")
    monkeypatch.setattr(routing, "_service", lambda name: service)
    client = TestClient(app)
    sim = client.post("/api/v1/simulate", json={"night": "2025-10-04", "n_particles": 100}).json()
    crews = client.get("/api/v1/scenarios").json()["crews"]
    with ThreadPoolExecutor(max_workers=1) as pool:
        loader = pool.submit(service.ensure_loaded)
        assert entered.wait(1)
        try:
            start = time.perf_counter()
            health = client.get("/api/v1/health").json()
            plan = client.post(
                "/api/v1/plan", json={"simulation_id": sim["simulation_id"], "crews": crews}
            )
            assert time.perf_counter() - start < 1
            assert health["routing_status"] == "loading"
            assert plan.status_code == 200
            assert plan.json()["meta"]["source"] == "mock"
            assert any("routing_loading" in w for w in plan.json()["meta"]["warnings"])
            assert not loader.done()
        finally:
            release.set()
        loader.result(timeout=2)
    assert warmed.is_set() and service.status == "ready"


@pytest.mark.mock_only
def test_nodata_request_never_changes_later_summary(monkeypatch, tmp_path):
    import numpy as np
    import rasterio
    from fastapi.testclient import TestClient
    from pyproj import Transformer
    from rasterio.transform import from_origin

    from api.v1.services import landcover

    x, y = Transformer.from_crs(4326, 3035, always_xy=True).transform(25.4, 54.6)
    path = tmp_path / "forest.tif"
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=100,
        width=100,
        count=1,
        dtype="uint8",
        crs="EPSG:3035",
        nodata=0,
        transform=from_origin(x - 50000, y + 50000, 1000, 1000),
    ) as dst:
        dst.write(np.ones((100, 100), dtype="uint8"), 1)
        dst.update_tags(source_dataset="CLC2018", attribution="Regression fixture")
    service = landcover.CorineLandCoverService(path)
    monkeypatch.setenv("LANDCOVER_BACKEND", "corine")
    monkeypatch.setattr(landcover, "_service", lambda name: service)
    client = TestClient(app)
    request = {"night": "2025-10-04", "n_particles": 100, "seed": 7}
    before = client.post("/api/v1/simulate", json=request).json()
    obs = {"lat": 53.7, "lon": 27.3, "time": "2025-10-04T23:40:00+03:00"}
    bad = client.post(
        "/api/v1/assimilate", json={"simulation_id": before["simulation_id"], "observation": obs}
    )
    assert bad.status_code == 200 and bad.json()["meta"]["source"] == "mock"
    after = client.post("/api/v1/simulate", json=request).json()
    assert before["simulation_id"] == after["simulation_id"]
    assert before["landcover_summary"] == after["landcover_summary"]
    assert after["landcover_summary"]["forest"] == 1
    assert service.name == "corine"
    assert client.get("/api/v1/layers/landcover").json()["placeholder"] is False


def test_landcover_point_has_shared_metadata_and_request_id():
    from fastapi.testclient import TestClient

    from api.v1.schemas.common import Meta

    response = TestClient(app).get(
        "/api/v1/landcover/point?lat=54.687&lon=25.279", headers={"X-Request-ID": "review-point"}
    )
    assert response.status_code == 200
    meta = Meta.model_validate(response.json()["meta"])
    assert meta.request_id == "review-point" and meta.source == "mock"
    assert meta.synthetic is False


def test_forecast_staging_greedily_covers_two_weighted_road_clusters(monkeypatch):
    import networkx as nx
    import numpy as np

    from api.v1.services.model_adapter import ParticleSet
    from api.v1.services.osm_routing import OsmRoutingService, RoadGraph
    from api.v1.services.routing import Place
    from core.config import load_params

    monkeypatch.setitem(load_params()["routing"], "urban_source", "osm")
    graph = nx.MultiDiGraph(crs="EPSG:4326")
    for node in range(7):
        graph.add_node(node, x=25 + node * 0.01, y=54.5)
    for node in range(6):
        for a, b in [(node, node + 1), (node + 1, node)]:
            graph.add_edge(a, b, highway="tertiary", length=650, travel_time=60)
    service = OsmRoutingService(graph=RoadGraph(graph))
    particles = ParticleSet(lon=np.array([25.01] * 8 + [25.05] * 8), lat=np.full(16, 54.5))
    crews = [Place(25.0, 54.5, id="a"), Place(25.06, 54.5, id="b")]
    first, _ = service.stage(particles, crews)
    second, _ = service.stage(particles, crews)
    assert first == second
    assert len({(p.lon, p.lat) for p in first}) == 2
    assert all(25.0 <= p.lon <= 25.06 for p in first)


@pytest.mark.mock_only
def test_staging_uses_original_forecast_for_assimilated_plan(monkeypatch):
    import numpy as np
    from fastapi.testclient import TestClient

    from api.v1.services import routing
    from api.v1.services.routing import MockRoutingService
    from api.v1.store import store

    seen = []

    class RecordingRouting(MockRoutingService):
        name = "osm"

        def stage(self, particles, crews):
            seen.append(particles.lon.copy())
            return crews, []

    monkeypatch.setattr(routing, "_service", lambda name: RecordingRouting())
    client = TestClient(app)
    prior = client.post("/api/v1/simulate", json={"night": "2025-10-04", "n_particles": 100}).json()
    observation = client.get("/api/v1/scenarios").json()["nights"][0]["demo_observation"]
    child = client.post(
        "/api/v1/assimilate",
        json={"simulation_id": prior["simulation_id"], "observation": observation},
    ).json()
    crews = client.get("/api/v1/scenarios").json()["crews"]
    response = client.post(
        "/api/v1/plan",
        json={"simulation_id": child["simulation_id"], "crews": crews, "staging": "forecast"},
    )
    assert response.status_code == 200, response.text
    assert np.array_equal(seen[0], store.get(prior["simulation_id"]).products.particles.lon)
    assert not np.array_equal(seen[0], store.get(child["simulation_id"]).products.particles.lon)
    assert all(
        f["properties"]["mode"] == "forecast"
        for f in response.json()["staging_positions"]["features"]
    )
    assert response.json()["meta"]["synthetic"] is True


def test_ring_cut_does_not_drop_a_long_edge_entering_zone():
    import networkx as nx
    import numpy as np

    from api.v1.services.osm_routing import OsmRoutingService, RoadGraph

    graph = nx.MultiDiGraph(crs="EPSG:4326")
    for node in range(4):
        graph.add_node(node, x=25 + node * 0.001, y=54.5)
    # An eligible roadblock on one approach cannot block a second edge whose
    # only outside node lies beyond the ring.
    for u, v in [(0, 1), (1, 2), (0, 3)]:
        graph.add_edge(u, v, highway="tertiary", length=1000, travel_time=60)
    road = RoadGraph(graph)
    distance = np.array([0.0, 500.0, 3000.0, 3000.0])
    assert OsmRoutingService._min_cut(road, distance, 1000, origins=[2, 3]) is None
    assert len(OsmRoutingService._min_cut(road, distance, 4000, origins=[2, 3])) == 2


def test_loading_mock_cannot_return_cross_border_route_between_valid_inputs():
    import pytest

    from api.v1.errors import ApiError
    from api.v1.services.routing import MockRoutingService, Place, RouteTarget
    from core.borders import inside_lithuania

    assert inside_lithuania([25.383, 25.625], [54.309, 54.2]).all()
    with pytest.raises(ApiError) as error:
        MockRoutingService().route(Place(25.383, 54.309), RouteTarget(25.625, 54.2))
    assert error.value.status == 422 and error.value.code == "route_outside_lithuania"


def test_link_filter_reads_all_highway_values_and_parallel_edges():
    import networkx as nx

    from api.v1.services.osm_routing import RoadGraph

    graph = nx.MultiDiGraph(crs="EPSG:4326")
    for node in range(3):
        graph.add_node(node, x=25 + node * 0.001, y=54.5)
    graph.add_edge(0, 1, highway="secondary", travel_time=1, length=100)
    graph.add_edge(0, 1, highway="primary_link", travel_time=2, length=100)
    graph.add_edge(1, 2, highway=["secondary", "primary_link"], travel_time=1, length=100)
    road = RoadGraph(graph)
    assert road.has_link.tolist() == [True, True, True]
    assert road.edges[(road.idx[1], road.idx[2])].is_link


def test_no_admissible_checkpoints_never_silently_drops_crews(monkeypatch):
    from fastapi.testclient import TestClient

    from api.v1.services import routing
    from api.v1.services.routing import CheckpointPlan, MockRoutingService

    class EmptyCheckpoints(MockRoutingService):
        def checkpoints(self, *args, **kwargs):
            return CheckpointPlan([], 0, source="osm")

    monkeypatch.setattr(routing, "_service", lambda name: EmptyCheckpoints())
    client = TestClient(app)
    sim = client.post("/api/v1/simulate", json={"night": "2025-10-04", "n_particles": 100}).json()
    crews = client.get("/api/v1/scenarios").json()["crews"]
    response = client.post(
        "/api/v1/plan", json={"simulation_id": sim["simulation_id"], "crews": crews}
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "checkpoints_unavailable"


def test_corine_buffer_measures_cell_rectangle_distance(monkeypatch):
    from types import SimpleNamespace

    import numpy as np
    from rasterio.transform import from_origin

    from api.v1.services.osm_routing import corine_urban_flags
    from core import landcover

    data = np.zeros((5, 5), dtype=np.uint8)
    data[2, 1] = 4
    raster = SimpleNamespace(
        data=data,
        transform=from_origin(0, 500, 100, 100),
        to_grid=SimpleNamespace(transform=lambda lon, lat: (lon, lat)),
    )
    monkeypatch.setattr(landcover, "get_raster", lambda: raster)
    flags = corine_urban_flags(
        np.array([310.0, 400.0, 400.01, 390.0]), np.array([310.0, 250.0, 250.0, 390.0]), 200
    )
    assert flags.tolist() == [True, True, False, False]


def test_all_new_review_contract_fields_are_optional():
    from api.v1.schemas.plan import PlanRequest

    schemas = app.openapi()["components"]["schemas"]
    additions = {
        "Meta": ["warnings"],
        "Health": ["routing_status"],
        "PlanKpi": [
            "sealed",
            "checkpoints_needed_to_seal",
            "staffed_checkpoints",
            "leak_share_strict",
        ],
        "PlanResponse": ["staging_positions"],
        "CheckpointProps": ["ring_km"],
        "LandcoverPoint": ["meta"],
    }
    for model, fields in additions.items():
        for field in fields:
            assert field in schemas[model]["properties"]
            assert field not in schemas[model].get("required", []), (model, field)
    assert "staging" not in schemas["PlanRequest"].get("required", [])
    assert PlanRequest.model_fields["staging"].default == "forecast"


def test_partial_routing_fallback_cannot_be_marked_model(monkeypatch):
    from fastapi.testclient import TestClient

    from api.v1.services import landcover, model_adapter, routing
    from api.v1.services.landcover import MockLandCoverService
    from api.v1.services.model_adapter import MockModelAdapter
    from api.v1.services.routing import MockRoutingService

    class RealLabelModel(MockModelAdapter):
        def simulate(self, *args, **kwargs):
            result = super().simulate(*args, **kwargs)
            result.source = "model"
            return result

    class RealLabelCover(MockLandCoverService):
        name = "corine"
        request_source = "corine"

    class PartialRouting(MockRoutingService):
        name = "osm"

        def route(self, start, *args, **kwargs):
            result = super().route(start, *args, **kwargs)
            result.source = "mock" if start.id == "vsat-tribonys" else "osm"
            return result

        def checkpoints(self, *args, **kwargs):
            result = super().checkpoints(*args, **kwargs)
            result.source = "osm"
            return result

    monkeypatch.setattr(model_adapter, "_adapter", lambda name: RealLabelModel())
    monkeypatch.setattr(landcover, "_service", lambda name: RealLabelCover())
    monkeypatch.setattr(routing, "_service", lambda name: PartialRouting())
    client = TestClient(app)
    sim = client.post("/api/v1/simulate", json={"night": "2025-10-04", "n_particles": 100}).json()
    assert sim["meta"]["source"] == "model"
    crews = client.get("/api/v1/scenarios").json()["crews"]
    response = client.post(
        "/api/v1/plan", json={"simulation_id": sim["simulation_id"], "crews": crews}
    )
    assert response.status_code == 200, response.text
    assert response.json()["meta"]["source"] == "mock"
    assert any("fallback" in warning for warning in response.json()["meta"]["warnings"])
