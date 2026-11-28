"""One test group per /api/v1 endpoint, plus contract-file and determinism checks."""

import json
from datetime import date
from itertools import pairwise
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from shapely.geometry import shape

from api.main import app
from api.v1 import schemas as s
from api.v1.mocks.trajectories import demo_observation
from api.v1.store import store
from core.config import load_params

client = TestClient(app)
V1 = "/api/v1"
NIGHT = "2025-10-04"
AOI = load_params()["aoi"]


# --- helpers -----------------------------------------------------------------------


def post(path, body, status=200):
    r = client.post(V1 + path, json=body)
    assert r.status_code == status, r.text
    return r.json()


def get(path, status=200):
    r = client.get(V1 + path)
    assert r.status_code == status, r.text
    return r.json()


def strip_meta(obj):
    if isinstance(obj, dict):
        return {k: strip_meta(v) for k, v in obj.items() if k != "meta"}
    if isinstance(obj, list):
        return [strip_meta(v) for v in obj]
    return obj


def _ring_ccw(ring) -> bool:
    return sum((x2 - x1) * (y2 + y1) for (x1, y1), (x2, y2) in pairwise(ring)) < 0


def assert_geojson_fc(fc, geom_types, in_aoi=True):
    assert fc["type"] == "FeatureCollection"
    ids = [f["id"] for f in fc["features"]]
    assert len(ids) == len(set(ids)), "feature ids must be unique"
    for f in fc["features"]:
        assert f["type"] == "Feature" and isinstance(f["properties"], dict)
        g = f["geometry"]
        assert g["type"] in geom_types
        shp = shape(g)
        assert shp.is_valid and not shp.is_empty, f
        if g["type"] in ("Polygon", "MultiPolygon"):
            polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
            for poly in polys:
                for i, ring in enumerate(poly):
                    assert ring[0] == ring[-1] and len(ring) >= 4
                    assert _ring_ccw(ring) == (i == 0), "RFC 7946: exterior CCW, holes CW"
        if in_aoi:
            minx, miny, maxx, maxy = shp.bounds
            assert AOI["lon_min"] - 1 <= minx and maxx <= AOI["lon_max"] + 1
            assert AOI["lat_min"] - 1 <= miny and maxy <= AOI["lat_max"] + 1


def assert_nested_contours(fc):
    feats = sorted(fc["features"], key=lambda f: f["properties"]["level"])
    assert [f["properties"]["level"] for f in feats] == [0.5, 0.8, 0.95]
    areas = [f["properties"]["area_km2"] for f in feats]
    assert areas[0] < areas[1] < areas[2], areas
    geoms = [shape(f["geometry"]) for f in feats]
    for inner, outer in pairwise(geoms):
        assert inner.difference(outer).area <= 0.01 * inner.area, "levels must be nested"


@pytest.fixture(scope="module")
def sim():
    return post("/simulate", {"night": NIGHT})


@pytest.fixture(scope="module")
def obs(sim):
    return demo_observation(store.get(sim["simulation_id"]).result)


@pytest.fixture(scope="module")
def assimilated(sim, obs):
    return post("/assimilate", {"simulation_id": sim["simulation_id"], "observation": obs})


@pytest.fixture(scope="module")
def crews():
    return [{k: c[k] for k in ("id", "lat", "lon")} for c in get("/scenarios")["crews"]]


# --- /health, /scenarios, /layers/landcover -----------------------------------------


@pytest.mark.mock_only
def test_health():
    h = s.Health.model_validate(get("/health"))
    assert (h.model_backend, h.routing_backend, h.landcover_backend) == ("mock", "mock", "mock")
    assert h.meta.api_version == "1.0" and h.meta.source == "mock"


def test_scenarios():
    sc = s.Scenarios.model_validate(get("/scenarios"))
    nights = {str(n.night): n for n in sc.nights}
    assert "2025-10-04" in nights and len(nights) >= 2
    assert nights["2025-10-04"].balloons_reported == 25
    assert len(sc.crews) == 6 and all(c.synthetic for c in sc.crews)
    assert [c.agency for c in sc.crews].count("VSAT") == 3
    assert [c.agency for c in sc.crews].count("police") == 3
    assert {o.name for o in sc.collector_origins} >= {"Vilnius", "Šalčininkai", "Eišiškės"}
    assert (sc.airport.lat, sc.airport.lon, sc.airport.buffer_km) == (54.6341, 25.2858, 10)
    assert sc.meta.synthetic is True


def test_layers_landcover():
    raw = get("/layers/landcover")
    layer = s.LandcoverLayer.model_validate(raw)
    assert layer.type in ("wms", "xyz", "geojson") and layer.placeholder
    assert "CORINE Land Cover 2018" in layer.attribution
    assert [i["class"] for i in raw["legend"]] == list(s.LandcoverShares.model_fields)


# --- /simulate -----------------------------------------------------------------------


@pytest.mark.mock_only
def test_simulate(sim):
    r = s.SimulationResponse.model_validate(sim)
    assert_geojson_fc(sim["particles"], {"Point"})
    assert_geojson_fc(sim["contours"], {"Polygon", "MultiPolygon"})
    assert_geojson_fc(sim["heatmap"], {"Point"})
    assert_nested_contours(sim["contours"])
    assert len(r.particles.features) == 2000
    assert abs(sum(f.properties.weight for f in r.particles.features) - 1) < 1e-4
    assert max(f.properties.intensity for f in r.heatmap.features) == 1.0
    assert abs(sum(r.landcover_summary.model_dump().values()) - 1) < 1e-3
    zone80 = next(f for f in sim["contours"]["features"] if f["properties"]["level"] == 0.8)
    assert r.stats.zone80_area_km2 == zone80["properties"]["area_km2"]
    assert 150 < r.stats.zone80_area_km2 < 600, "mock prior zone should be a few hundred km2"
    assert r.meta.source == "mock" and r.meta.synthetic is False


@pytest.mark.mock_only
def test_country_shares_are_exclusive_and_sum_to_one(sim, assimilated):
    for body in (sim, assimilated, post("/simulate", {"night": "2026-01-27"})):
        st = s.SimulationStats.model_validate(body["stats"])
        total = st.share_in_lithuania + st.share_back_to_belarus + st.share_outside_lithuania
        assert abs(total - 1) < 1e-9, st
    st = sim["stats"]
    assert st["share_in_lithuania"] > 0.8 and st["share_back_to_belarus"] > 0


def test_country_shares_other_countries():
    """A landing in Latvia counts as 'outside', not as Belarus or Lithuania."""
    from api.v1.services.model_adapter import ParticleSet, SimulationResult
    from api.v1.services.products import build_products, stats

    # Vilnius, Lida (BY), Daugavpils (LV), Suwałki (PL)
    lon, lat = [25.28, 25.30, 26.53, 22.93], [54.687, 53.89, 55.87, 54.10]
    ps = ParticleSet(lon=lon, lat=lat)
    res = SimulationResult.from_particles(
        ps, kind="forward", night=date(2025, 10, 4), seed=1, source="mock", synthetic=False
    )
    st = stats(build_products(res))
    assert (st["share_in_lithuania"], st["share_back_to_belarus"], st["share_outside_lithuania"]) == (
        0.25, 0.25, 0.5,
    )  # fmt: skip


@pytest.mark.mock_only
def test_simulate_caps_particles_and_is_deterministic():
    body = {"night": NIGHT, "n_particles": 5000, "seed": 7}
    a, b = post("/simulate", body), post("/simulate", body)
    assert len(a["particles"]["features"]) == 2000 and a["n_particles"] == 5000
    assert strip_meta(a) == strip_meta(b)
    c = post("/simulate", {**body, "seed": 8})
    assert c["particles"] != a["particles"] and c["simulation_id"] != a["simulation_id"]


def test_simulate_unknown_night():
    err = post("/simulate", {"night": "2019-01-01"}, status=404)
    assert err["error"]["code"] == "night_not_available"


# --- /assimilate ---------------------------------------------------------------------


@pytest.mark.mock_only
def test_assimilate_shrinks_zone(sim, assimilated, obs):
    r = s.AssimilationResponse.model_validate(assimilated)
    assert_geojson_fc(assimilated["contours"], {"Polygon", "MultiPolygon"})
    assert_nested_contours(assimilated["contours"])
    ba = r.before_after
    assert ba.zone80_area_km2_before == sim["stats"]["zone80_area_km2"]
    assert ba.zone80_area_km2_after < ba.zone80_area_km2_before
    assert 5 <= ba.zone80_area_km2_after <= 20
    assert ba.reduction_pct > 90
    assert r.parent_simulation_id == sim["simulation_id"] != r.simulation_id
    assert r.meta.synthetic is True, "synthetic radar observation must be flagged"


@pytest.mark.mock_only
def test_scenario_demo_observation_forms_zone_at_contact(sim):
    """The /scenarios contact (Rūdninkai forest) is far from the mock tracks: zone at contact."""
    night = next(n for n in get("/scenarios")["nights"] if n["night"] == NIGHT)
    obs = night["demo_observation"]
    assert obs["synthetic"] is True and (obs["lat"], obs["lon"]) == (54.3695, 25.1835)
    a = post("/assimilate", {"simulation_id": sim["simulation_id"], "observation": obs})
    zone = next(f for f in a["contours"]["features"] if f["properties"]["level"] == 0.8)
    c = shape(zone["geometry"]).centroid
    assert abs(c.x - obs["lon"]) < 0.02 and abs(c.y - obs["lat"]) < 0.02
    assert 5 <= a["before_after"]["zone80_area_km2_after"] <= 20
    assert a["stats"]["airport_risk"]["probability"] < 0.05, "a forest landing does not pass VNO"
    assert a["meta"]["synthetic"] is True


@pytest.mark.mock_only
def test_assimilate_real_observation_not_synthetic(sim, obs):
    a = post(
        "/assimilate",
        {"simulation_id": sim["simulation_id"], "observation": {**obs, "synthetic": False}},
    )
    assert a["meta"]["synthetic"] is False


@pytest.mark.parametrize(
    "patch,code,status",
    [
        ({"simulation_id": "sim_missing"}, "simulation_not_found", 404),
        ({"observation": {"lat": 50.0, "lon": 20.0, "time": "2025-10-04T22:00:00+03:00"}}, "outside_aoi", 422),
        ({"observation": {"lat": 54.6, "lon": 25.5, "time": "2025-10-10T22:00:00+03:00"}}, "outside_night", 422),
        ({"observation": {"lat": 54.6, "lon": 25.5, "time": "2025-10-04T22:00:00"}}, "validation_error", 422),
    ],
)  # fmt: skip
def test_assimilate_errors(sim, obs, patch, code, status):
    body = {"simulation_id": sim["simulation_id"], "observation": obs, **patch}
    err = s.ErrorResponse.model_validate(post("/assimilate", body, status=status))
    assert err.error.code == code


# --- /plan ---------------------------------------------------------------------------


@pytest.mark.mock_only
def test_plan(assimilated, crews):
    raw = post(
        "/plan", {"simulation_id": assimilated["simulation_id"], "crews": crews, "n_checkpoints": 3}
    )
    p = s.PlanResponse.model_validate(raw)
    assert_geojson_fc(raw["routes"], {"LineString"})
    assert_geojson_fc(raw["route_segments"], {"LineString"})
    assert_geojson_fc(raw["checkpoints"], {"Point"})
    assert [f.properties.crew_id for f in p.routes.features] == [c["id"] for c in crews]
    assert [f.properties.rank for f in p.checkpoints.features] == [1, 2, 3]

    # roles: one crew to cargo, remaining crews to checkpoints 1..3
    cargo = [f for f in p.routes.features if f.properties.role == "to_cargo"]
    assert len(cargo) == 1
    a = cargo[0].properties
    assert a.is_assigned and a.checkpoint_rank is None
    assert cargo[0].geometry.coordinates[-1] == p.target.geometry.coordinates
    others = [f for f in p.routes.features if f.properties.role == "to_checkpoint"]
    assert not any(f.properties.is_assigned for f in others)
    assert set(f.properties.checkpoint_rank for f in others) == {1, 2, 3}
    cp_xy = {f.properties.rank: f.geometry.coordinates for f in p.checkpoints.features}
    for f in others:
        assert f.geometry.coordinates[-1] == cp_xy[f.properties.checkpoint_rank]

    assert abs(a.eta_min - (a.dispatch_min + a.drive_min + a.walk_min)) < 0.2
    assert p.kpi.crew_eta_min == a.eta_min and p.kpi.collector_eta_min == p.collector_eta_min
    assert abs(p.kpi.margin_min - (p.collector_eta_min - p.kpi.crew_eta_min)) < 0.11

    # segments: per crew, drive (+ walk) legs that rebuild the route and its minutes
    for r in p.routes.features:
        segs = [
            f for f in p.route_segments.features if f.properties.crew_id == r.properties.crew_id
        ]
        assert [f.properties.mode for f in segs] in (["drive"], ["drive", "walk"])
        mins = {f.properties.mode: f.properties.minutes for f in segs}
        assert mins["drive"] == r.properties.drive_min
        assert mins.get("walk", 0.0) == r.properties.walk_min
        joined = list(segs[0].geometry.coordinates)
        for f in segs[1:]:
            joined += f.geometry.coordinates[1:]
        assert joined == r.geometry.coordinates
    assert p.meta.synthetic is True, "default crews are synthetic"


def test_route_segments_split_walk_leg():
    from api.v1.mocks.routing import mock_route
    from api.v1.services.routing import Place, RouteTarget

    r = mock_route(Place(25.40, 54.32), RouteTarget(25.50, 54.58, "offroad"))
    (m1, c1, _), (m2, c2, t2) = r.segments()
    assert (m1, m2) == ("drive", "walk") and t2 > 0 and c1[-1] == c2[0]
    assert c1 + c2[1:] == r.coords and len(c2) == 2


@pytest.mark.mock_only
def test_plan_more_crews_than_checkpoints(sim, crews):
    raw = post("/plan", {"simulation_id": sim["simulation_id"], "crews": crews, "n_checkpoints": 1})
    roles = [
        (f["properties"]["role"], f["properties"]["checkpoint_rank"])
        for f in raw["routes"]["features"]
    ]
    assert roles.count(("to_cargo", None)) == 1
    assert roles.count(("to_checkpoint", 1)) == len(crews) - 1


def test_plan_errors(sim, crews):
    dup = [crews[0], crews[0]]
    err = post("/plan", {"simulation_id": sim["simulation_id"], "crews": dup}, status=422)
    assert err["error"]["code"] == "duplicate_crew_id"
    err = post("/plan", {"simulation_id": sim["simulation_id"], "crews": []}, status=422)
    assert err["error"]["code"] == "validation_error"


# --- /backtrack ----------------------------------------------------------------------


@pytest.mark.mock_only
def test_backtrack():
    raw = post(
        "/backtrack", {"find": {"lat": 54.62, "lon": 25.40, "time": "2025-10-05T01:30:00+03:00"}}
    )
    b = s.BacktrackResponse.model_validate(raw)
    assert_geojson_fc(raw["launch_contours"], {"Polygon", "MultiPolygon"})
    assert_geojson_fc(raw["launch_points"], {"Point"})
    assert_nested_contours(raw["launch_contours"])
    assert b.share_in_belarus > 0.8, "launch areas are mostly inside Belarus"
    # the mock keeps every track: totals equal the kept points
    assert b.n_traced == b.n_launch_points and b.share_in_belarus_all == b.share_in_belarus
    assert [h.rank for h in b.top_hotspots] == [1, 2, 3]
    assert b.top_hotspots[0].share >= b.top_hotspots[-1].share
    assert b.meta.synthetic is False


# --- /finds, /validate ---------------------------------------------------------------

SAMPLE_FINDS = "tests/fixtures/finds_sample.csv"


def test_finds(monkeypatch):
    monkeypatch.setenv("FINDS_CSV", SAMPLE_FINDS)
    raw = get("/finds")
    fc = s.FindsResponse.model_validate(raw)
    assert len(fc.features) == 15
    located = {
        "type": "FeatureCollection",
        "features": [f for f in raw["features"] if f["geometry"]],
    }
    assert_geojson_fc(located, {"Point"}, in_aoi=False)  # SAMPLE-013 is outside on purpose
    by_id = {f.id: f for f in fc.features}
    assert by_id["SAMPLE-005"].geometry is None, "empty municipality / precision none"
    assert by_id["SAMPLE-009"].geometry is None, "unknown municipality is not geocoded"
    assert all(f.properties.geocoded is False for f in fc.features)
    one = by_id["SAMPLE-006"].properties
    assert one.count == 12 and one.precision == "village" and one.country == "LT"
    assert one.report_date == date(2025, 10, 22) and one.notes == "sample row"
    assert by_id["SAMPLE-009"].properties.night_of is None
    assert by_id["SAMPLE-008"].properties.country == "LV"
    assert by_id["SAMPLE-008"].geometry is not None, "Latvian municipality is geocoded"
    assert by_id["SAMPLE-003"].properties.municipalities == [
        "Šalčininkai district", "Varėna district",
    ]  # fmt: skip
    assert by_id["SAMPLE-001"].properties.municipalities == ["Vilnius district"]
    assert by_id["SAMPLE-005"].properties.municipalities == []
    night = s.FindsResponse.model_validate(get("/finds?night=2025-10-21"))
    assert [f.id for f in night.features] == ["SAMPLE-006", "SAMPLE-007", "SAMPLE-008"]
    assert [f["id"] for f in get("/finds?type=DRONE")["features"]] == ["SAMPLE-007", "SAMPLE-011"]
    assert (
        by_id["SAMPLE-013"].geometry is not None and by_id["SAMPLE-013"].properties.in_aoi is False
    )
    assert by_id["SAMPLE-005"].properties.in_aoi is False, "null geometry -> in_aoi false"
    assert by_id["SAMPLE-001"].properties.in_aoi is True
    assert get("/finds?night=2025-10-21")["meta"]["source"] == "mock"
    assert strip_meta(raw) == strip_meta(get("/finds")), "mock geocoding is deterministic"


def test_finds_district_set_uses_union_centroid():
    from api.v1.mocks.geocoding import geocode

    a = geocode(["Šalčininkai district"], "x", precision="district")
    b = geocode(["Varėna district"], "x", precision="district")
    both = geocode(["Šalčininkai district", "Varėna district"], "x", precision="district-set")
    assert min(a[0], b[0]) < both[0] < max(a[0], b[0])
    assert both == geocode(
        ["Šalčininkai district", "Varėna district"], "y", precision="district-set"
    )
    assert geocode(["Šalčininkai district", "Atlantis"], "x", precision="district-set") is not None
    assert geocode([], "x", precision="village") is None
    assert geocode(["Vilnius district"], "x", precision="none") is None


def test_finds_real_dataset(monkeypatch):
    """The committed data/history/finds.csv loads and is served."""
    monkeypatch.delenv("FINDS_CSV", raising=False)
    raw = get("/finds")
    fc = s.FindsResponse.model_validate(raw)
    assert len(fc.features) == 45
    assert {f.properties.country for f in fc.features} == {"LT", "LV"}
    for f in fc.features:
        p = f.properties
        empty = not p.municipalities or p.precision == "none"
        if empty:
            assert f.geometry is None, f.id
        if p.country == "LV" and not empty:
            assert f.geometry is not None, f.id
    located = [f for f in raw["features"] if f["geometry"]]
    assert_geojson_fc({"type": "FeatureCollection", "features": located}, {"Point"}, in_aoi=False)


@pytest.mark.parametrize(
    "field,value", [("type", "ufo"), ("precision", "exact"), ("country", "PL")]
)
def test_finds_bad_enum(monkeypatch, tmp_path, field, value):
    rows = Path(SAMPLE_FINDS).read_text(encoding="utf-8").splitlines()
    header = rows[0].split(",")
    cells = rows[1].split(",")
    cells[header.index(field)] = value
    bad = tmp_path / "finds.csv"
    bad.write_text("\n".join([rows[0], ",".join(cells)]) + "\n", encoding="utf-8")
    monkeypatch.setenv("FINDS_CSV", str(bad))
    err = get("/finds", status=503)["error"]
    assert err["code"] == "finds_dataset_invalid" and value in err["message"]


def test_finds_bad_csv(monkeypatch, tmp_path):
    bad = tmp_path / "finds.csv"
    bad.write_text("date,night,district\n", encoding="utf-8")
    monkeypatch.setenv("FINDS_CSV", str(bad))
    assert get("/finds", status=503)["error"]["code"] == "finds_dataset_invalid"


def test_geocoding_matches_municipality_names():
    from api.v1.mocks.geocoding import match_municipality

    assert match_municipality("Vilniaus r.") == ("vilnius_district", "district")
    assert match_municipality("Vilnius district") == ("vilnius_district", "district")
    assert match_municipality("Vilniaus m. sav.") == ("vilnius_city", "city")
    assert match_municipality("Šalčininkų rajonas")[0] == "salcininkai_district"
    assert match_municipality("Druskininkai") == ("druskininkai", "plain")
    assert match_municipality("Atlantis") is None
    assert match_municipality("Druskininkai municipality") == ("druskininkai", "plain")
    assert match_municipality("Krāslava municipality", "LV") == ("kraslava", "plain")
    assert match_municipality("Augšdaugava municipality", "LV")[0] == "augsdaugava"
    assert match_municipality("Krāslava municipality", "LT") is None


def test_validate(monkeypatch, sim):
    monkeypatch.setenv("FINDS_CSV", SAMPLE_FINDS)
    v = s.ValidationResponse.model_validate(
        post("/validate", {"simulation_id": sim["simulation_id"]})
    )
    # legacy fields: every find of the night, as points
    assert str(v.night) == NIGHT and v.n_finds == 11 and v.n_located == 10
    assert v.sector_km2 == 4.0
    for rates in (v, v.baseline_single_trajectory):
        assert rates.hit_rate_top20 is not None and rates.hit_rate_top50 is not None
        assert rates.hit_rate_top20 <= rates.hit_rate_top50
    assert {h.event_id for h in v.finds} == {
        f"SAMPLE-{i:03d}" for i in (1, 2, 3, 4, 5, 10, 11, 12, 13, 14, 15)
    }
    for h in v.finds:
        assert h.in_top20 <= h.in_top50
        assert h.in_top50 == (h.sector_rank is not None and h.sector_rank <= 50)
    assert v.meta.synthetic is False


def test_validate_scored_excludes_non_landings(monkeypatch, sim):
    monkeypatch.setenv("FINDS_CSV", SAMPLE_FINDS)
    v = s.ValidationResponse.model_validate(
        post("/validate", {"simulation_id": sim["simulation_id"]})
    )
    sc = v.scored
    # balloon + LT + point/village/district + geometry + in AOI only
    assert sc.finds_used == ["SAMPLE-001", "SAMPLE-002", "SAMPLE-004", "SAMPLE-015"]
    excluded = {
        "SAMPLE-003": "district-set", "SAMPLE-005": "no geometry", "SAMPLE-010": "cache",
        "SAMPLE-011": "drone", "SAMPLE-012": "pickup", "SAMPLE-013": "outside AOI",
        "SAMPLE-014": "Latvia",
    }  # fmt: skip
    assert not set(excluded) & set(sc.finds_used)
    assert sc.n_finds == len(sc.finds_used)
    for a, b in (
        (sc.hit_rate_top20, sc.hit_rate_top50),
        (sc.baseline_single_trajectory_top20, sc.baseline_single_trajectory_top50),
    ):
        assert a is not None and b is not None and a <= b

    lift = v.district_lift
    ids = [e.event_id for e in lift.finds]
    # balloon district / district-set finds overlapping Lithuania-in-AOI
    assert ids == ["SAMPLE-003", "SAMPLE-004", "SAMPLE-015"]
    for e in lift.finds:
        assert e.area_share > 0 and abs(e.lift - e.p_mass / e.area_share) < 0.01
    assert lift.finds[0].municipalities == ["Šalčininkai district", "Varėna district"]
    assert abs(lift.mean_lift - sum(e.lift for e in lift.finds) / 3) < 0.01
    lifts = sorted(e.lift for e in lift.finds)
    assert lift.n_entries == 3 and lift.median_lift == lifts[1]
    assert lift.share_lift_gt1 == round(sum(v > 1 for v in lifts) / 3, 4)


def test_validate_types_affects_only_legacy(monkeypatch, sim):
    monkeypatch.setenv("FINDS_CSV", SAMPLE_FINDS)
    body = {"simulation_id": sim["simulation_id"]}
    full = post("/validate", body)
    only = post("/validate", {**body, "types": ["balloon"]})
    assert only["n_finds"] == 8 and only["n_located"] == 7
    assert {h["event_id"] for h in only["finds"]} == {
        f"SAMPLE-{i:03d}" for i in (1, 2, 3, 4, 5, 13, 14, 15)
    }
    assert only["scored"] == full["scored"] and only["district_lift"] == full["district_lift"]
    drones = post("/validate", {**body, "types": ["drone", "cache"]})
    assert {h["event_id"] for h in drones["finds"]} == {"SAMPLE-010", "SAMPLE-011"}
    err = post("/validate", {**body, "types": ["ufo"]}, status=422)
    assert err["error"]["code"] == "validation_error"


def test_district_lift_above_one_when_zone_covers_municipality():
    """Forecast mass concentrated on a municipality -> lift > 1; elsewhere -> lift < 1."""
    from api.v1.mocks.geocoding import CENTROIDS_LT
    from api.v1.services.finds import validate
    from api.v1.services.model_adapter import ParticleSet, SimulationResult
    from api.v1.services.products import build_products
    from core.history.finds import Find

    lat0, lon0 = CENTROIDS_LT["salcininkai_district"]
    r = np.random.default_rng(0)
    ps = ParticleSet(lon=lon0 + r.normal(0, 0.05, 500), lat=lat0 + r.normal(0, 0.03, 500))
    res = SimulationResult.from_particles(
        ps, kind="forward", night=date(2025, 10, 4), seed=1, source="mock", synthetic=False
    )

    def find(eid, munis, precision):
        return Find(
            event_id=eid, type="balloon", country="LT", night_of=date(2025, 10, 4),
            report_date=None, time_local=None, municipality=" / ".join(munis), place=None,
            count=1, packs=None, found_by=None, precision=precision, terrain=None,
            source_url=None, notes=None, municipalities=munis,
        )  # fmt: skip

    out = validate(
        build_products(res),
        [
            find("in", ["Šalčininkai district"], "district"),
            find("set", ["Šalčininkai district", "Varėna district"], "district-set"),
            find("far", ["Ignalina district"], "district"),
        ],
    )["district_lift"]
    lift = {e["event_id"]: e["lift"] for e in out["finds"]}
    assert lift["in"] > 1 and lift["set"] > 1
    assert lift["far"] < 1
    assert lift["in"] > lift["set"], "a larger area dilutes the lift"
    assert (out["n_entries"], out["share_lift_gt1"]) == (3, round(2 / 3, 4))
    assert out["median_lift"] == sorted(lift.values())[1]


@pytest.mark.mock_only
def test_district_lift_summary_empty(monkeypatch):
    monkeypatch.setenv("FINDS_CSV", SAMPLE_FINDS)
    other = post("/simulate", {"night": "2025-11-28", "n_particles": 200})
    dl = post("/validate", {"simulation_id": other["simulation_id"]})["district_lift"]
    assert dl == {
        "n_entries": 0, "share_lift_gt1": None, "median_lift": None, "mean_lift": None,
        "finds": [],
    }  # fmt: skip


@pytest.mark.mock_only
def test_validate_no_finds(monkeypatch):
    monkeypatch.setenv("FINDS_CSV", SAMPLE_FINDS)
    other = post("/simulate", {"night": "2025-11-28", "n_particles": 200})
    v = post("/validate", {"simulation_id": other["simulation_id"]})
    assert (v["n_finds"], v["hit_rate_top20"], v["baseline_single_trajectory"]["hit_rate_top50"]) == (
        0, None, None,
    )  # fmt: skip
    err = post("/validate", {"simulation_id": "sim_missing"}, status=404)
    assert err["error"]["code"] == "simulation_not_found"


# --- cross-cutting -------------------------------------------------------------------


def test_error_shape_and_request_id():
    r = client.get(V1 + "/does-not-exist", headers={"X-Request-ID": "abc-123"})
    assert r.status_code == 404 and r.headers["X-Request-ID"] == "abc-123"
    assert s.ErrorResponse.model_validate(r.json()).error.code == "not_found"
    r = client.get(V1 + "/health", headers={"X-Request-ID": "abc-123"})
    assert r.json()["meta"]["request_id"] == "abc-123"


def test_cors_default_origins():
    for origin in ("http://localhost:3000", "http://localhost:5173"):
        r = client.options(
            V1 + "/simulate", headers={"Origin": origin, "Access-Control-Request-Method": "POST"}
        )
        assert r.headers.get("access-control-allow-origin") == origin
    r = client.options(
        V1 + "/simulate",
        headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in r.headers


def _era5_cached() -> bool:
    from model import config as mcfg

    return any(mcfg.ERA5_DIR.glob("era5_pl_*.nc"))


def test_real_backend_health(monkeypatch):
    monkeypatch.setenv("MODEL_BACKEND", "real")
    assert get("/health")["model_backend"] == "real"


@pytest.mark.skipif(
    not _era5_cached(), reason="needs ERA5 in data/era5 (model/scripts/download_era5.py)"
)
def test_real_backend_backtrack(monkeypatch):
    monkeypatch.setenv("MODEL_BACKEND", "real")
    find = {"lat": 54.38, "lon": 24.43, "time": "2025-10-04T19:00:00Z"}
    body = post("/backtrack", {"find": find})
    s.BacktrackResponse.model_validate(body)
    assert body["meta"]["source"] == "era5_backtest"
    assert_geojson_fc(body["launch_contours"], {"Polygon", "MultiPolygon"}, in_aoi=False)
    assert_nested_contours(body["launch_contours"])
    assert body["share_in_belarus"] >= 0.9  # model keeps belarus launches (coarse api outline)
    assert 1 <= len(body["top_hotspots"]) <= 3
    # find on a night without cached wind -> 404
    err = post("/backtrack", {"find": {**find, "time": "2024-01-10T19:00:00Z"}}, status=404)
    assert err["error"]["code"] == "night_not_available"
    # the find time bounds the landings: a later find widens the landing window
    early = store_free_backtrack({**find, "time": "2025-10-04T18:30:00Z"})
    late = store_free_backtrack({**find, "time": "2025-10-05T03:00:00Z"})
    assert early["launch_contours"] != late["launch_contours"]
    # no find time: landings sampled over the incident night
    no_time = post("/backtrack", {"find": {"lat": 54.38, "lon": 24.43, "time": None, "night": NIGHT}})
    assert no_time["find"]["time"] is None and no_time["share_in_belarus"] >= 0.9
    # any point inside the era5 region works; outside -> clear 422
    other = post("/backtrack", {"find": {"lat": 54.9, "lon": 25.9, "time": "2025-10-04T22:00:00Z"}})
    assert other["meta"]["source"] == "era5_backtest" and other["launch_contours"]["features"]
    err = post("/backtrack", {"find": {"lat": 57.2, "lon": 25.0, "time": "2025-10-04T22:00:00Z"}}, status=422)
    assert err["error"]["code"] == "outside_aoi"


def store_free_backtrack(find):
    return post("/backtrack", {"find": find, "seed": 3})


@pytest.mark.skipif(
    not _era5_cached(), reason="needs ERA5 in data/era5 (model/scripts/download_era5.py)"
)
def test_real_backend_simulate(monkeypatch):
    monkeypatch.setenv("MODEL_BACKEND", "real")
    body = post("/simulate", {"night": NIGHT, "n_particles": 500})
    s.SimulationResponse.model_validate(body)
    assert body["meta"]["source"] == "era5_backtest" and body["meta"]["synthetic"] is False
    assert_geojson_fc(body["contours"], {"Polygon", "MultiPolygon"})
    assert_nested_contours(body["contours"])
    res = store.get(body["simulation_id"]).result
    for k in (
        "viability",
        "share_in_lithuania_launched",
        "share_back_to_belarus",
        "share_outside_lithuania",
        "partial",
        "launch_centroid",
    ):
        assert k in res.params, k
    # stats shares are over all launched balloons (result.params), not the lt-conditioned set
    st = body["stats"]
    assert (st["share_in_lithuania"], st["share_back_to_belarus"], st["share_outside_lithuania"]) == (
        res.params["share_in_lithuania_launched"], res.params["share_back_to_belarus"],
        res.params["share_outside_lithuania"],
    )  # fmt: skip
    from model import config as mcfg

    n_sim = max(500, mcfg.N_DEFAULT)  # real model never runs fewer than N_DEFAULT
    assert body["n_particles"] == n_sim and res.params["n_requested"] == 500
    assert res.model_state is not None and res.model_state.sim().tracks.shape[0] == n_sim
    assert 0 < len(res.model_state.tracks_sample) <= 40
    # no wind cached for this night -> 404
    err = post("/simulate", {"night": "2024-01-10"}, status=404)
    assert err["error"]["code"] == "night_not_available"


# --- MODEL_BACKEND=cached: precomputed real-model demo (demo_cache/, no ERA5 needed) ---

DEMO_DIR = Path(__file__).resolve().parents[1] / "demo_cache" / "20251004"


def strip_ids(obj):
    """meta and simulation ids differ between the live run and the cache (ids hash the source)."""
    drop = {"meta", "simulation_id", "parent_simulation_id"}
    if isinstance(obj, dict):
        return {k: strip_ids(v) for k, v in obj.items() if k not in drop}
    if isinstance(obj, list):
        return [strip_ids(v) for v in obj]
    return obj


def _demo_step(name):
    m = json.loads((DEMO_DIR / "manifest.json").read_text())
    st = next(x for x in m["steps"] if x["name"] == name)
    return st["request"], json.loads((DEMO_DIR / st["response"]).read_text())


def test_cached_backend_demo_scenario(monkeypatch):
    monkeypatch.setenv("MODEL_BACKEND", "cached")
    monkeypatch.setenv("LANDCOVER_BACKEND", "mock")  # reference landcover_summary is from the mock
    assert get("/health")["model_backend"] == "cached"
    req, ref = _demo_step("simulate")
    body = post("/simulate", req)
    s.SimulationResponse.model_validate(body)
    res = store.get(body["simulation_id"]).result
    assert res.source == "demo_cached" and body["meta"]["source"] == "demo_cached"
    # mock land cover is a warning, it does not turn model results into "mock"
    assert any("land-cover" in w for w in body["meta"]["warnings"])
    # shares over all launched balloons (result.params), not over the lt-conditioned particles
    assert body["stats"]["share_in_lithuania"] == res.params["share_in_lithuania_launched"] < 0.9
    assert strip_ids(body) == strip_ids(ref)  # identical to the real backend's response
    # any seed / n for the demo night serves the same prior
    other = post("/simulate", {"night": NIGHT, "n_particles": 300})
    assert other["stats"] == ref["stats"]
    parent = body["simulation_id"]
    # the ui flow: the demo radar track comes from /scenarios, chained contact by contact
    track = get("/scenarios")["nights"][0]["demo_observations"]
    assert len(track) == 3 and track[-1]["last_contact"] is True  # marks 1, 2 and contact lost
    for i, obs in enumerate(track, 1):
        _, ref = _demo_step(f"assimilate_{i}")
        body = post("/assimilate", {"simulation_id": parent, "observation": obs})
        s.AssimilationResponse.model_validate(body)
        assert body["meta"]["source"] == "demo_cached"
        assert strip_ids(body) == strip_ids(ref)
        parent = body["simulation_id"]
    assert body["before_after"]["zone80_area_km2_after"] < 200  # last contact: tens of km²
    req, ref = _demo_step("backtrack")
    body = post("/backtrack", req)
    s.BacktrackResponse.model_validate(body)
    assert body["meta"]["source"] == "demo_cached"
    # kept launch points are all in belarus by construction; the honest share is over all tracks
    assert body["share_in_belarus"] == 1.0 and 0.3 < body["share_in_belarus_all"] < 0.95
    assert body["n_traced"] == 5000 and body["n_launch_points"] < body["n_traced"]
    assert len(body["launch_points"]["features"]) <= body["n_launch_points"]
    assert strip_ids(body) == strip_ids(ref)


def test_cached_backend_without_era5(monkeypatch):
    """a lean deploy (no ERA5): inputs outside the demo cache get a clear 422, never a 501."""
    from api.v1.services import model_adapter

    monkeypatch.setenv("MODEL_BACKEND", "cached")
    monkeypatch.setattr(model_adapter, "_era5_available", lambda: False)
    err = post("/simulate", {"night": "2025-10-03"}, status=404)
    assert err["error"]["code"] == "night_not_available"
    sim_id = post("/simulate", {"night": NIGHT})["simulation_id"]
    req, _ = _demo_step("assimilate_1")
    far = {**req["observation"], "lon": req["observation"]["lon"] + 0.2}
    err = post("/assimilate", {"simulation_id": sim_id, "observation": far}, status=422)
    assert err["error"]["code"] == "not_in_demo_cache" and len(err["error"]["details"]["demo_contacts"]) == 3
    req, _ = _demo_step("backtrack")
    err = post("/backtrack", {"find": {**req["find"], "lat": req["find"]["lat"] + 0.1}}, status=422)
    assert err["error"]["code"] == "not_in_demo_cache" and err["error"]["details"]["demo_find"]


@pytest.mark.skipif(
    not _era5_cached(), reason="needs ERA5 in data/era5 (model/scripts/download_era5.py)"
)
def test_cached_backend_misses_run_live_with_era5(monkeypatch):
    """with ERA5 on the server, a contact or find outside the cache is computed live."""
    monkeypatch.setenv("MODEL_BACKEND", "cached")
    sim_id = post("/simulate", {"night": NIGHT})["simulation_id"]
    req, _ = _demo_step("assimilate_1")
    a1 = post("/assimilate", {"simulation_id": sim_id, "observation": req["observation"]})
    assert a1["meta"]["source"] == "demo_cached"
    # a different second contact: the cached chain is replayed live, then this contact applied
    other = {**req["observation"], "time": "2025-10-04T18:00:00Z", "lat": 54.12, "lon": 24.38}
    a2 = post("/assimilate", {"simulation_id": a1["simulation_id"], "observation": other})
    assert a2["meta"]["source"] == "era5_backtest"
    assert a2["before_after"]["zone80_area_km2_before"] == a1["before_after"]["zone80_area_km2_after"]
    req, _ = _demo_step("backtrack")
    bt = post("/backtrack", {"find": {**req["find"], "lat": req["find"]["lat"] + 0.1}})
    assert bt["meta"]["source"] == "era5_backtest" and bt["launch_contours"]["features"]


def test_simulation_result_from_contours():
    """The real adapter may return contours only; products must still be complete."""
    from api.v1.services.model_adapter import SimulationResult
    from api.v1.services.products import build_products, contours_fc, heatmap_fc, stats

    contours = {
        f["properties"]["level"]: shape(f["geometry"])
        for f in post("/simulate", {"night": NIGHT})["contours"]["features"]
    }
    res = SimulationResult.from_contours(
        contours, kind="forward", night=date(2025, 10, 4), seed=1, source="model", synthetic=False
    )
    pr = build_products(res)
    assert pr.pseudo_particles
    fc = contours_fc(pr)
    assert_nested_contours(fc)
    assert len(heatmap_fc(pr)["features"]) > 10
    assert 0 <= stats(pr)["airport_risk"]["probability"] <= 1


# --- contract files ------------------------------------------------------------------


def test_openapi_snapshot_up_to_date():
    from scripts.export_contracts import OPENAPI, render_openapi

    assert OPENAPI.exists(), "run: uv run python scripts/export_contracts.py"
    assert json.loads(OPENAPI.read_text()) == json.loads(render_openapi()), (
        "API changed: run uv run python scripts/export_contracts.py"
    )


@pytest.mark.mock_only
def test_examples_up_to_date_and_valid():
    from scripts.export_contracts import EXAMPLES, build_examples

    models = {
        "health": s.Health, "scenarios": s.Scenarios, "layers_landcover": s.LandcoverLayer,
        "simulate": s.SimulationResponse, "assimilate": s.AssimilationResponse,
        "plan": s.PlanResponse, "backtrack": s.BacktrackResponse,
        "finds": s.FindsResponse, "validate": s.ValidationResponse,
        "finds_report_gnss": s.FieldFindResponse, "finds_report_map_click": s.FieldFindResponse,
        "finds_field_report": s.FindsResponse, "find_detail": s.FindDetailResponse,
        "launch_stats": s.LaunchStatsResponse,
        "error_404": s.ErrorResponse, "error_422": s.ErrorResponse,
    }  # fmt: skip
    current = build_examples()
    assert set(current) == set(models)
    for name, (req, resp) in current.items():
        path = EXAMPLES / f"{name}.response.json"
        assert path.exists(), "run: uv run python scripts/export_contracts.py"
        saved = json.loads(path.read_text())
        models[name].model_validate(saved["body"])
        assert json.loads((EXAMPLES / f"{name}.request.json").read_text()) == req
        assert strip_meta(saved) == strip_meta(resp), f"{name} example stale: re-run export"
