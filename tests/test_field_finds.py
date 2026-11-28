"""Field reports: POST /finds, GET /finds (origin), GET /finds/{id}, DELETE /finds, /launch-stats."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from api.main import app
from api.v1 import schemas as s
from api.v1.services import field_finds as ffs
from api.v1.services.model_adapter import MockModelAdapter, ModelNotAvailable
from core.borders import inside_lithuania
from core.config import load_params

V1 = "/api/v1"
SAMPLE_FINDS = "tests/fixtures/finds_sample.csv"
client = TestClient(app)

# Rūdninkai forest, inside LT and the AOI
LAT, LON = 54.3760, 25.1690


@pytest.fixture(autouse=True)
def db(monkeypatch, tmp_path):
    monkeypatch.setenv("FINDS_DB", str(tmp_path / "finds.db"))
    monkeypatch.setenv("FINDS_CSV", SAMPLE_FINDS)
    monkeypatch.delenv("DEMO_MODE", raising=False)
    ffs.reset_store()
    yield tmp_path / "finds.db"
    ffs.reset_store()


def recent(**delta) -> str:
    return (datetime.now(UTC) - timedelta(**(delta or {"hours": 1}))).isoformat()


def report(status=201, **kw):
    body = {"lat": LAT, "lon": LON, "time": recent(), "accuracy_m": 8.0, **kw}
    r = client.post(V1 + "/finds", json=body)
    assert r.status_code == status, r.text
    return r.json()


def get(path, status=200):
    r = client.get(V1 + path)
    assert r.status_code == status, r.text
    return r.json()


@pytest.mark.mock_only  # mock adapter: backtracks a find from any night
def test_report_gnss_stored_backtracked_and_listed():
    assert get("/launch-stats")["n_finds_used"] == 0
    raw = report(packs=500, notes="box in the forest")
    b = s.FieldFindResponse.model_validate(raw)
    p = b.find.properties
    assert p.event_id.startswith("FR-") and b.find.id == p.event_id
    assert (p.origin, p.type, p.country, p.precision) == ("field_report", "balloon", "LT", "point")
    assert (p.found_by, p.position_source, p.accuracy_m) == ("field report", "gnss", 8.0)
    assert p.in_aoi is True and p.geocoded is True and p.synthetic is False
    assert p.municipality is None and p.municipalities == []
    assert p.source_url == f"/api/v1/finds/{p.event_id}"
    assert p.packs == 500 and p.notes == "box in the forest"
    assert b.find.geometry.coordinates == (LON, LAT)
    assert b.backtrack is not None and p.backtrack_id
    assert b.backtrack.share_in_belarus > 0.8
    assert b.backtrack.find.lat == LAT
    assert b.meta.synthetic is False and not b.meta.warnings
    assert b.launch_stats.n_finds_used == 1 and len(b.launch_stats.top_hotspots) == 3

    fc = s.FindsResponse.model_validate(get("/finds?origin=field_report"))
    assert [f.id for f in fc.features] == [p.event_id]
    assert get("/launch-stats")["n_finds_used"] == 1
    report(lat=54.30, lon=25.05)
    st = s.LaunchStatsResponse.model_validate(get("/launch-stats"))
    assert st.n_finds_used == 2 and st.n_synthetic_finds == 0
    assert [f.properties.level for f in st.launch_density.features] == [0.5, 0.8, 0.95]
    assert st.top_hotspots[0].share >= st.top_hotspots[-1].share
    assert st.updated_at is not None and st.meta.synthetic is False


def test_finds_all_lists_field_reports_first_newest_first():
    a = report()["find"]["id"]
    b = report(lat=54.30, lon=25.05)["find"]["id"]
    ids = [f["id"] for f in get("/finds")["features"]]
    assert ids[:2] == [b, a] and len(ids) == 17, "15 sample rows + 2 field reports"
    hist = get("/finds?origin=historical")
    assert len(hist["features"]) == 15
    assert all(f["properties"]["origin"] == "historical" for f in hist["features"])
    assert all(f["properties"]["synthetic"] is False for f in hist["features"])
    assert all(f["properties"]["position_note"] is None for f in hist["features"])
    assert hist["meta"]["synthetic"] is False
    assert [f["id"] for f in get("/finds?origin=field_report")["features"]] == [b, a]
    get("/finds?origin=bogus", status=422)


def test_finds_night_and_type_filters_apply_to_field_reports():
    report(time="2025-10-05T01:00:00+03:00", position_source="map_click")
    d = report(type="drone", position_source="map_click", time="2025-10-05T01:00:00+03:00")
    night = get("/finds?origin=field_report&night=2025-10-04")["features"]
    assert len(night) == 2
    assert get("/finds?origin=field_report&night=2025-10-05")["features"] == []
    drones = get("/finds?type=DRONE")["features"]
    assert drones[0]["id"] == d["find"]["id"]
    assert {f["id"] for f in drones[1:]} == {"SAMPLE-007", "SAMPLE-011"}


@pytest.mark.parametrize(
    ("patch", "status", "code"),
    [
        ({"lat": 54.10, "lon": 25.60}, 422, "outside_lithuania"),  # Belarus
        ({"lat": 48.85, "lon": 2.35}, 422, "outside_lithuania"),  # Paris
        ({"lat": 55.71, "lon": 21.13}, 422, "outside_aoi"),  # Klaipėda: LT, west of the AOI
        ({"time": "2025-10-05T00:20:00"}, 422, "validation_error"),  # no timezone
        ({"time": "minutes ago"}, 422, "validation_error"),
        ({"accuracy_m": 0}, 422, "validation_error"),
        ({"accuracy_m": -3}, 422, "validation_error"),
        ({"accuracy_m": 5001}, 422, "validation_error"),
        ({"notes": "x" * 501}, 422, "validation_error"),
        ({"type": "ufo"}, 422, "validation_error"),
        ({"position_source": "glonass"}, 422, "validation_error"),
    ],
)
def test_report_validation(patch, status, code):
    raw = report(status=status, **patch)
    assert set(raw) == {"error"} and raw["error"]["code"] == code
    assert get("/finds?origin=field_report")["features"] == [], "rejected reports are not stored"


def test_belarus_test_point_is_really_outside_lithuania():
    assert not bool(inside_lithuania(25.60, 54.10))
    assert bool(inside_lithuania(LON, LAT))


def test_report_time_limits():
    now = datetime.now(UTC)
    assert report(422, time=(now + timedelta(minutes=30)).isoformat())["error"]["code"] == (
        "find_time_in_future"
    )
    report(201, time=(now + timedelta(minutes=5)).isoformat())
    old = (now - timedelta(days=15)).isoformat()
    assert report(422, time=old)["error"]["code"] == "find_time_too_old"
    report(201, time=(now - timedelta(days=13)).isoformat())
    # map_click is the synthetic demo: replaying a past demo night is allowed, the future is not
    assert report(201, time=old, position_source="map_click")["find"]["properties"]["synthetic"]
    future = (now + timedelta(hours=1)).isoformat()
    assert report(422, time=future, position_source="map_click")["error"]["code"] == (
        "find_time_in_future"
    )


@pytest.mark.mock_only  # mock adapter: backtracks a find from any night
def test_accuracy_warning():
    assert not report(accuracy_m=100)["meta"].get("warnings")
    raw = report(accuracy_m=250)
    assert raw["meta"]["warnings"] and "accuracy_m 250 > 100 m" in raw["meta"]["warnings"][0]
    assert raw["find"]["properties"]["accuracy_m"] == 250


@pytest.mark.mock_only  # mock adapter: backtracks a find from any night
def test_position_notes_and_synthetic_labels():
    g = report()
    assert g["find"]["properties"]["position_note"] == "GNSS (Galileo-enabled)"
    assert g["meta"]["synthetic"] is False and g["find"]["properties"]["synthetic"] is False
    m = report(position_source="map_click")
    assert m["find"]["properties"]["position_note"] == "Map click (demo)"
    assert m["meta"]["synthetic"] is True and m["find"]["properties"]["synthetic"] is True
    assert m["backtrack"]["meta"]["synthetic"] is True, "backtrack built on a synthetic input"
    assert get("/finds?origin=field_report")["meta"]["synthetic"] is True
    st = get("/launch-stats")
    assert st["n_synthetic_finds"] == 1 and st["meta"]["synthetic"] is True
    for body in (g, m, get("/finds"), get("/scenarios"), st):
        assert "verified" not in json.dumps(body).lower()


@pytest.mark.mock_only  # mock adapter: backtracks a find from any night
def test_idempotent_double_tap():
    first = client.post(
        V1 + "/finds",
        json={
            "lat": LAT,
            "lon": LON,
            "time": recent(),
            "accuracy_m": 5,
            "client_request_id": "tap-1",
        },
    )
    assert first.status_code == 201
    body = {**json.loads(first.request.content)}
    second = client.post(V1 + "/finds", json=body)
    assert second.status_code == 200, second.text
    a, b = first.json(), second.json()
    assert a["find"]["id"] == b["find"]["id"]
    assert a["backtrack"]["launch_contours"] == b["backtrack"]["launch_contours"]
    assert any("repeat of client_request_id" in w for w in b["meta"]["warnings"])
    assert len(get("/finds?origin=field_report")["features"]) == 1
    assert get("/launch-stats")["n_finds_used"] == 1, "repeat does not count twice"
    conflict = client.post(V1 + "/finds", json={**body, "lat": 54.30, "lon": 25.05})
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "client_request_id_conflict"


def test_concurrent_double_tap_creates_one_record():
    body = {"lat": LAT, "lon": LON, "time": recent(), "accuracy_m": 5, "client_request_id": "tap-2"}
    with ThreadPoolExecutor(4) as ex:
        rs = list(ex.map(lambda _: client.post(V1 + "/finds", json=body), range(4)))
    assert sorted(r.status_code for r in rs) == [200, 200, 200, 201]
    assert len({r.json()["find"]["id"] for r in rs}) == 1
    assert len(get("/finds?origin=field_report")["features"]) == 1


@pytest.mark.mock_only  # mock adapter: backtracks a find from any night
def test_backtrack_failure_keeps_the_report(monkeypatch):
    def boom(self, find, n, seed):
        raise ModelNotAvailable("real backtrack not available")

    monkeypatch.setattr(MockModelAdapter, "backtrack", boom)
    raw = report()
    b = s.FieldFindResponse.model_validate(raw)
    assert b.backtrack is None and b.find.properties.backtrack_id is None
    assert any("backtrack failed (backend_not_available" in w for w in b.meta.warnings)
    assert b.launch_stats.n_finds_used == 0
    detail = get(f"/finds/{b.find.id}")
    assert detail["backtrack"] is None and detail["meta"]["warnings"]
    assert [f["id"] for f in get("/finds?origin=field_report")["features"]] == [b.find.id]


@pytest.mark.mock_only  # mock adapter: backtracks a find from any night
def test_unexpected_backtrack_error_keeps_the_report(monkeypatch):
    def boom(self, find, n, seed):
        raise RuntimeError("bug")

    monkeypatch.setattr(MockModelAdapter, "backtrack", boom)
    raw = report()
    assert raw["backtrack"] is None
    assert any("internal_error" in w for w in raw["meta"]["warnings"])


@pytest.mark.mock_only  # mock adapter: backtracks a find from any night
def test_backtrack_uses_find_time_and_deterministic_seed(monkeypatch):
    seen = []
    orig = MockModelAdapter.backtrack

    def spy(self, find, n, seed):
        seen.append((find.lat, find.lon, find.time, n, seed))
        return orig(self, find, n, seed)

    monkeypatch.setattr(MockModelAdapter, "backtrack", spy)
    t = recent(minutes=30)
    eid = report(time=t)["find"]["id"]
    lat, lon, ft, n, seed = seen[0]
    assert (lat, lon, n) == (LAT, LON, 1000)
    assert ft == datetime.fromisoformat(t) and seed == ffs.seed_for(eid)


@pytest.mark.mock_only  # mock adapter: backtracks a find from any night
def test_persistence_across_restart(db):
    eid = report()["find"]["id"]
    ffs.reset_store()  # server restart: the next request reopens the same file
    with TestClient(app) as c2:  # lifespan opens the store at startup
        ids = [f["id"] for f in c2.get(V1 + "/finds?origin=field_report").json()["features"]]
        assert ids == [eid]
        assert c2.get(V1 + "/launch-stats").json()["n_finds_used"] == 1
        assert c2.get(V1 + f"/finds/{eid}").json()["backtrack"] is not None
    assert db.exists()


@pytest.mark.mock_only  # mock adapter: backtracks a find from any night
def test_find_detail():
    raw = report()
    d = s.FindDetailResponse.model_validate(get(f"/finds/{raw['find']['id']}"))
    assert d.find.id == raw["find"]["id"] and d.backtrack is not None
    assert d.backtrack.top_hotspots[0].lat == raw["backtrack"]["top_hotspots"][0]["lat"]
    h = s.FindDetailResponse.model_validate(get("/finds/SAMPLE-001"))
    assert h.find.properties.origin == "historical" and h.backtrack is None
    assert get("/finds/FR-NOPE", status=404)["error"]["code"] == "find_not_found"


def test_delete_needs_demo_mode(monkeypatch):
    report()
    r = client.delete(V1 + "/finds?origin=field_report")
    assert r.status_code == 403 and r.json()["error"]["code"] == "demo_mode_disabled"
    assert len(get("/finds?origin=field_report")["features"]) == 1
    monkeypatch.setenv("DEMO_MODE", "1")
    assert client.delete(V1 + "/finds?origin=historical").status_code == 422
    r = client.delete(V1 + "/finds?origin=field_report")
    assert r.status_code == 200 and r.json()["deleted"] == 1
    assert get("/finds?origin=field_report")["features"] == []
    assert len(get("/finds")["features"]) == 15, "historical rows untouched"
    assert get("/launch-stats")["n_finds_used"] == 0


@pytest.mark.parametrize(
    ("t", "night", "time_local"),
    [
        ("2025-10-05T02:00:00+03:00", "2025-10-04", "02:00"),  # 02:00 Vilnius -> previous date
        ("2025-10-04T23:00:00Z", "2025-10-04", "02:00"),  # same instant in UTC
        ("2025-10-05T11:59:00+03:00", "2025-10-04", "11:59"),
        ("2025-10-05T12:00:00+03:00", "2025-10-05", "12:00"),
        ("2025-10-04T21:30:00+03:00", "2025-10-04", "21:30"),
    ],
)
def test_night_of(t, night, time_local):
    p = report(time=t, position_source="map_click")["find"]["properties"]
    assert (p["night_of"], p["time_local"]) == (night, time_local)
    assert ffs.night_of(datetime.fromisoformat(t)) == date.fromisoformat(night)


def test_validate_counts_field_reported_point_balloons():
    sim = client.post(V1 + "/simulate", json={"night": "2025-10-04"}).json()
    demo = get("/scenarios")["nights"][0]["demo_find"]
    eid = report(**{k: v for k, v in demo.items() if v is not None})["find"]["id"]
    drone = report(type="drone", position_source="map_click", time=demo["time"])["find"]["id"]
    other = report(position_source="map_click", time="2025-10-21T23:00:00+03:00")["find"]["id"]
    v = s.ValidationResponse.model_validate(
        client.post(V1 + "/validate", json={"simulation_id": sim["simulation_id"]}).json()
    )
    assert eid in v.scored.finds_used, "balloon, LT, precision point, in AOI"
    assert drone not in v.scored.finds_used and other not in v.scored.finds_used
    hit = next(h for h in v.finds if h.event_id == eid)
    assert hit.geocoded is True  # sector_rank may be null: mock prior misses Rūdninkai
    assert {h.event_id for h in v.finds} >= {eid, drone}
    assert v.meta.synthetic is True, "a map_click report was used"


def test_scenarios_demo_find_is_a_valid_map_click_report():
    sc = s.Scenarios.model_validate(get("/scenarios"))
    df = sc.nights[0].demo_find
    assert df is not None and df.position_source == "map_click"
    assert bool(inside_lithuania(df.lon, df.lat))
    assert ffs.night_of(df.time) == sc.nights[0].night
    assert all(n.demo_find is None for n in sc.nights[1:])
    raw = report(**df.model_dump(mode="json", exclude_none=True))
    assert raw["find"]["properties"]["synthetic"] is True and raw["backtrack"] is not None


@pytest.mark.mock_only  # mock adapter: backtracks a find from any night
def test_launch_prior_passed_to_simulate_only_when_enabled(monkeypatch):
    seen = []
    orig = MockModelAdapter.simulate

    def spy(self, night, n, seed, params):
        seen.append(dict(params))
        return orig(self, night, n, seed, params)

    monkeypatch.setattr(MockModelAdapter, "simulate", spy)
    report()
    body = {"night": "2025-10-04", "n_particles": 200}
    client.post(V1 + "/simulate", json=body)
    assert "launch_prior" not in seen[-1], "default model.use_launch_prior: false"
    monkeypatch.setitem(load_params()["model"], "use_launch_prior", True)
    r = client.post(V1 + "/simulate", json=body)
    assert r.status_code == 200
    assert seen[-1]["launch_prior"] == get("/launch-stats")["top_hotspots"]
