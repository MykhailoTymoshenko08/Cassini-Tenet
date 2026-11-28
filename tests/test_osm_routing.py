"""OsmRoutingService on a small synthetic graph (no download), plus an integration test on the
real demo graph that is skipped when data/roads/*.pkl is missing.

Synthetic layout (lon/lat near 25 E, 54.5 N):

    left grid (tertiary)  --A====B====C--  right grid (track) = the zone
    24.90 .. 25.02             bridge         25.06 .. 25.08

A-B-C is the only connection ("Bridge road", secondary).
"""

import math
import time

import networkx as nx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import box

from api.main import app
from api.v1 import schemas as s
from api.v1.services.osm_routing import OsmRoutingService, RoadGraph
from api.v1.services.routing import Place, RouteTarget
from core.config import ROOT, load_params

SPEED = {"tertiary": 60, "secondary": 70, "track": 20}
A, B, C = 1001, 1002, 1003


def _len_m(lon1, lat1, lon2, lat2):
    kx = 111_320 * math.cos(math.radians((lat1 + lat2) / 2))
    return math.hypot((lon2 - lon1) * kx, (lat2 - lat1) * 110_574)


def _grid(G, start_id, lons, lats, hwy):
    ids = {}
    for i, lo in enumerate(lons):
        for j, la in enumerate(lats):
            n = start_id + i * 100 + j
            ids[(i, j)] = n
            G.add_node(n, x=lo, y=la)
    for (i, j), n in ids.items():
        for di, dj in ((1, 0), (0, 1)):
            m = ids.get((i + di, j + dj))
            if m:
                _road(G, n, m, hwy, f"{hwy} street")
    return ids


def _road(G, a, b, hwy, name):
    d = _len_m(G.nodes[a]["x"], G.nodes[a]["y"], G.nodes[b]["x"], G.nodes[b]["y"])
    for u, v in ((a, b), (b, a)):
        G.add_edge(u, v, highway=hwy, name=name, length=d, travel_time=d / (SPEED[hwy] / 3.6))


def synthetic_graph() -> nx.MultiDiGraph:
    G = nx.MultiDiGraph(crs="EPSG:4326")
    lats = [54.50, 54.505, 54.51, 54.515, 54.52]
    left = _grid(G, 10_000, [24.90 + 0.01 * i for i in range(13)], lats, "tertiary")
    right = _grid(G, 50_000, [25.06, 25.065, 25.07, 25.075, 25.08], lats, "track")
    G.add_node(A, x=25.025, y=54.51)
    G.add_node(B, x=25.04, y=54.51)
    G.add_node(C, x=25.055, y=54.51)
    _road(G, left[(12, 2)], A, "secondary", "Bridge road")
    _road(G, A, B, "secondary", "Bridge road")
    _road(G, B, C, "secondary", "Bridge road")
    _road(G, C, right[(0, 2)], "secondary", "Bridge road")
    return G


ZONE = box(25.0575, 54.4975, 25.0825, 54.5225)  # the right grid, lon/lat
ORIGINS = [Place(24.90, 54.50, name="West"), Place(24.90, 54.52, name="North-west")]


@pytest.fixture(scope="module")
def G():
    return synthetic_graph()


@pytest.fixture()
def svc(G):
    return OsmRoutingService(graph=RoadGraph(G))


@pytest.fixture(autouse=True)
def small_world(monkeypatch, request):
    """The synthetic graph is ~10 km wide: let origins sit closer than the real 10 km rule."""
    if "integration" not in request.node.name:
        monkeypatch.setitem(load_params()["routing"]["checkpoints"], "origin_min_km", 0)
        # synthetic graphs carry their own `urban` node flags
        monkeypatch.setitem(load_params()["routing"], "urban_source", "osm")


def test_snap_and_walk_leg(svc):
    node = (25.07, 54.51)
    on = svc.route(Place(24.95, 54.51), RouteTarget(*node))
    assert on.walk_km == 0 and on.walk_from is None and on.access_type == "track"
    near = svc.route(Place(24.95, 54.51), RouteTarget(25.07, 54.51 + 0.0027))  # ~300 m north
    assert 0.25 < near.walk_km < 0.35
    assert near.walk_min == pytest.approx(near.walk_km / 4 * 60, abs=0.2)
    assert near.access_type == "track"
    (m1, _, _), (m2, c2, _) = near.segments()
    assert (m1, m2) == ("drive", "walk") and c2[-1] == (25.07, 54.5127)
    far = svc.route(Place(24.95, 54.51), RouteTarget(25.07, 54.52 + 0.0072))  # ~800 m off
    assert far.walk_km > 0.5 and far.access_type == "offroad"


def test_eta_is_dispatch_drive_walk(svc):
    r = svc.route(Place(24.95, 54.51), RouteTarget(25.07, 54.5127))
    assert r.dispatch_min == load_params()["interception"]["dispatch_delay_min"]
    assert r.eta_min == pytest.approx(r.dispatch_min + r.drive_min + r.walk_min)
    coll = svc.route(Place(24.95, 54.51), RouteTarget(25.07, 54.5127), dispatch=False)
    assert coll.dispatch_min == 0 and coll.drive_min == r.drive_min


def test_reverse_dijkstra_matches_forward(svc, G):
    src, dst = 10_000 + 3 * 100 + 1, 50_000 + 4 * 100 + 4
    r = svc.route(Place(G.nodes[src]["x"], G.nodes[src]["y"]),
                  RouteTarget(G.nodes[dst]["x"], G.nodes[dst]["y"]))  # fmt: skip
    fwd = nx.shortest_path_length(G, src, dst, weight="travel_time") / 60
    assert r.drive_min == pytest.approx(fwd, abs=0.06)
    assert r.walk_km == 0
    assert r.coords[0] == (G.nodes[src]["x"], G.nodes[src]["y"])
    assert r.coords[-1] == (G.nodes[dst]["x"], G.nodes[dst]["y"])


def test_greedy_picks_bridge_first(svc, monkeypatch):
    monkeypatch.setitem(load_params()["routing"]["checkpoints"], "min_cut_max_area_km2", 0)
    plan = svc.checkpoints(ZONE, ORIGINS, k=2)
    first = plan.checkpoints[0]
    assert first.method == "route_hitting"
    assert (first.lon, first.lat) == (25.055, 54.51), "exact contour distance admits bridge node C"
    assert first.covers_share == 1.0 and first.road_name == "Bridge road"
    assert first.road_class == "secondary"
    assert len(plan.checkpoints) == 1, "nothing left to cover after the bridge"
    assert plan.coverage == 1.0
    assert plan.leak_share == 0.0, "cut is complete"


def test_min_cut_finds_single_bridge(svc):
    plan = svc.checkpoints(ZONE, ORIGINS, k=3)
    assert [c.method for c in plan.checkpoints] == ["min_cut"]
    cp = plan.checkpoints[0]
    bridge_chain = {(25.02, 54.51), (25.025, 54.51), (25.04, 54.51), (25.055, 54.51)}
    assert (cp.lon, cp.lat) in bridge_chain, "any node of the bridge road is a valid cut"
    assert sum(c.covers_share for c in plan.checkpoints) == pytest.approx(1.0)
    assert plan.leak_share == 0.0
    assert cp.ring_km == 2.0, "narrowest ring wins; ties go to the smaller radius"
    sizes = plan.cut_sizes_by_ring
    assert sizes[2] == 1 and all(s is None or s >= 1 for s in sizes.values())
    assert plan.sealed is True and plan.checkpoints_needed_to_seal == 1


def test_leak_share_with_second_road(G):
    """Two roads into the zone: one checkpoint leaks (collectors re-route), two cut it."""
    H = G.copy()
    _road(H, 10_000 + 12 * 100 + 4, 50_000 + 4, "tertiary", "Back road")  # NW -> zone, ~2.6 km
    svc = OsmRoutingService(graph=RoadGraph(H))
    one = svc.checkpoints(ZONE, ORIGINS, k=1)
    assert one.checkpoints[0].method == "min_cut", "only the staffed subset of the 2-node cut"
    assert one.checkpoints_needed_to_seal == 2 and one.sealed is False
    assert one.coverage <= 1
    assert one.leak_share == 1.0, "every collector re-routes over the other road"
    assert one.leak_share_fast == 1.0, "the back road adds only a few minutes"
    assert 0 <= one.median_detour_added_min < 10
    two = svc.checkpoints(ZONE, ORIGINS, k=2)
    assert [c.method for c in two.checkpoints] == ["min_cut", "min_cut"]
    assert two.leak_share == 0.0 and two.leak_share_fast == 0.0
    assert two.median_detour_added_min is None


def test_urban_nodes_are_not_candidates(G, monkeypatch):
    monkeypatch.setitem(load_params()["routing"]["checkpoints"], "min_cut_max_area_km2", 0)
    H = G.copy()
    for n in (A, B):
        H.nodes[n]["urban"] = True
    plan = OsmRoutingService(graph=RoadGraph(H)).checkpoints(ZONE, ORIGINS, k=1)
    cp = plan.checkpoints[0]
    assert (cp.lon, cp.lat) not in {(25.025, 54.51), (25.04, 54.51)}
    assert (cp.lon, cp.lat) == (25.055, 54.51), (
        "nearest eligible bridge node outside the original contour"
    )


def test_origins_moved_out_to_min_distance(svc, monkeypatch):
    from api.v1.services import geo

    monkeypatch.setitem(load_params()["routing"]["checkpoints"], "origin_min_km", 5)
    rg = svc.ensure_loaded()
    zone_buf = geo.geom_to_metric(ZONE).buffer(300)
    near = svc._dist_to_zone(rg, zone_buf, 32_000)
    cc = load_params()["routing"]["checkpoints"]
    far = svc._town_node(rg, zone_buf, near, Place(24.90, 54.51, name="far"), cc)
    assert rg.lon[far] == 24.90, "already >= 5 km: unchanged"
    near_town = svc._town_node(rg, zone_buf, near, Place(25.02, 54.51, name="near"), cc)
    assert 5000 <= near[near_town] <= 8000 and rg.lon[near_town] < 25.0, "moved out westwards"


def test_preferred_nodes(svc):
    rg = svc.ensure_loaded()
    assert rg.preferred[rg.idx[B]], "secondary road"
    assert not rg.preferred[rg.idx[50_000 + 2 * 100 + 2]], "middle of the track grid"
    assert not rg.preferred[rg.idx[50_000]], "track-only corner"
    assert rg.preferred[rg.idx[50_002]], "where the bridge road meets the tracks"


def test_preferred_road_to_track_junction():
    """An unclassified road meeting a track is preferred even below tertiary."""
    H = nx.MultiDiGraph(crs="EPSG:4326")
    for n, lon in ((1, 25.00), (2, 25.01), (3, 25.02)):
        H.add_node(n, x=lon, y=54.5)
    for u, v, hwy in ((1, 2, "unclassified"), (2, 3, "track")):
        for a, b in ((u, v), (v, u)):
            H.add_edge(a, b, highway=hwy, length=640.0, travel_time=60.0)
    rg = RoadGraph(H)
    assert [bool(rg.preferred[rg.idx[n]]) for n in (1, 2, 3)] == [False, True, False]


def test_forest_target_with_walk_is_offroad(svc, monkeypatch):
    from api.v1.services import osm_routing

    target = RouteTarget(25.07, 54.52 + 0.0036)  # ~400 m north of the top track row
    monkeypatch.setattr(osm_routing, "corine_class_at", lambda lon, lat: "agricultural")
    assert svc.route(Place(24.95, 54.51), target).access_type == "track"
    monkeypatch.setattr(osm_routing, "corine_class_at", lambda lon, lat: "forest")
    assert svc.route(Place(24.95, 54.51), target).access_type == "offroad"
    short = RouteTarget(25.07, 54.52 + 0.0018)  # ~200 m: under the 300 m rule
    assert svc.route(Place(24.95, 54.51), short).access_type == "track"


RASTER = ROOT / load_params()["landcover"]["path"]


@pytest.mark.skipif(not RASTER.exists(), reason=f"{RASTER} missing: run scripts/build_landcover.py")
def test_corine_urban_flags():
    from api.v1.services.osm_routing import corine_urban_flags

    # Vilnius old town, Rūdninkai forest demo point, ~150 m outside a built-up edge is buffered
    lon, lat = np.array([25.2870, 25.1835]), np.array([54.6800, 54.3695])
    assert corine_urban_flags(lon, lat, 0).tolist() == [True, False]
    assert corine_urban_flags(lon, lat, 200).tolist() == [True, False]
    many_lon = np.linspace(24.2, 26.0, 400)
    many_lat = np.linspace(54.0, 55.0, 400)
    assert (
        corine_urban_flags(many_lon, many_lat, 200).sum()
        >= corine_urban_flags(many_lon, many_lat, 0).sum()
    ), "buffer only adds urban cells"


def test_slip_roads_are_not_checkpoints():
    H = nx.MultiDiGraph(crs="EPSG:4326")
    for n, lon in ((1, 25.00), (2, 25.01), (3, 25.02), (4, 25.03)):
        H.add_node(n, x=lon, y=54.5)
    for u, v, hwy, name in ((1, 2, "primary", "Main road"), (2, 3, "primary_link", None),
                            (3, 4, "motorway", None)):  # fmt: skip
        for a, b in ((u, v), (v, u)):
            H.add_edge(a, b, highway=hwy, name=name, length=640.0, travel_time=30.0)
    rg = RoadGraph(H)
    slip = [bool(rg.has_link[rg.idx[n]]) for n in (1, 2, 3, 4)]
    assert slip == [False, True, True, True], "nodes touching a link or unnamed motorway"
    e = rg.best_edge_at(rg.idx[2])
    assert (e.hwy, e.name, e.is_link) == ("primary", "Main road", False), "name from main road"


def test_feasibility_with_crews(svc):
    from api.v1.services.planner import _feasibility

    plan = svc.checkpoints(ZONE, ORIGINS, k=1)
    cp = plan.checkpoints[0]
    dest = RouteTarget(cp.lon, cp.lat, "road")
    near_crew = Place(25.07, 54.51, id="east")  # inside the zone, next to the bridge
    late_crew = Place(24.90, 54.505, id="west")  # behind the collector origins
    for crew, expect in ((near_crew, True), (late_crew, False)):
        assigned = [(crew, svc.route(crew, dest), "to_checkpoint", cp.rank)]
        out_plan, _ = _feasibility(plan, assigned, ORIGINS, svc)
        assert out_plan.checkpoints[0].feasible is expect, crew.id
    assert plan.checkpoints[0].feasible is None, "cached plan is not mutated"
    unmanned, _ = _feasibility(plan, [], ORIGINS, svc)
    assert unmanned.checkpoints[0].feasible is False, "no crew -> infeasible"


def test_missing_graph_falls_back_to_mock(tmp_path):
    svc = OsmRoutingService(path=tmp_path / "missing.pkl")
    assert svc.name == "mock"
    r = svc.route(Place(25.40, 54.32), RouteTarget(25.50, 54.58))
    assert r.access_type is None and r.eta_min > 0
    plan = svc.checkpoints(ZONE, ORIGINS, k=2)
    assert plan.checkpoints and plan.checkpoints[0].method is None


# --- integration on the real demo graph ----------------------------------------------

GRAPH = ROOT / load_params()["routing"]["graph_path"]


@pytest.mark.skipif(not GRAPH.exists(), reason=f"{GRAPH} missing: run scripts/build_road_graph.py")
def test_plan_osm_integration(monkeypatch, capsys):
    """After load + warm-up: first /plan < 3 s, then 10 uncached plans with p95 < 2 s."""
    from api.v1.services.planner import warm_up
    from api.v1.services.routing import get_routing_service

    monkeypatch.setenv("ROUTING_BACKEND", "osm")
    svc = get_routing_service()
    assert svc.ensure_loaded() is not None  # load once, outside the timed calls
    warm_up()
    client = TestClient(app)
    crews = [{k: c[k] for k in ("id", "lat", "lon")} for c in load_params()["scenario"]["crews"]]

    def timed_plan(seed):
        body = {"night": "2025-10-04", "seed": seed}
        sim = client.post("/api/v1/simulate", json=body).json()
        t0 = time.perf_counter()
        r = client.post(
            "/api/v1/plan", json={"simulation_id": sim["simulation_id"], "crews": crews, "staging": "stations"}
        )
        return r, time.perf_counter() - t0

    r, first = timed_plan(1000)
    assert r.status_code == 200, r.text
    p = s.PlanResponse.model_validate(r.json())
    assert svc.name == "osm"
    assert p.checkpoints.features and all(
        f.properties.method in ("route_hitting", "min_cut") for f in p.checkpoints.features
    )
    assert all(f.properties.feasible is not None for f in p.checkpoints.features)
    assert p.kpi.checkpoints_leak_share is not None and p.kpi.feasible_checkpoints is not None
    assert sum(f.properties.role == "to_cargo" for f in p.routes.features) == 1
    assert first < 3.0, f"first /plan took {first:.2f} s"

    times = sorted(timed_plan(seed)[1] for seed in range(1001, 1011))
    p50, p95 = float(np.percentile(times, 50)), float(np.percentile(times, 95))
    with capsys.disabled():
        print(f"\n/plan osm: first {first:.2f} s, next 10: p50 {p50:.2f} s, p95 {p95:.2f} s")
    assert p95 < 2.0, f"p95 {p95:.2f} s"


def test_health_reports_osm(monkeypatch):
    monkeypatch.setenv("ROUTING_BACKEND", "osm")
    h = TestClient(app).get("/api/v1/health").json()
    assert h["routing_backend"] == "osm"
