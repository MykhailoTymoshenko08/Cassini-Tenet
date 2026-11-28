import json

import pytest
from fastapi.testclient import TestClient

from api import schemas as s
from api.main import app
from core.config import load_params

client = TestClient(app)
NIGHT = "2025-10-03"
OBS = {"night": NIGHT, "lat": 54.6, "lon": 25.6, "time": "2025-10-03T22:00:00+03:00"}


def test_params_load():
    p = load_params()
    assert p["aoi"]["lon_min"] == 22.5
    assert abs(sum(m["weight"] for m in p["balloon"]["cruise_alt_km"]) - 1) < 1e-9
    assert abs(sum(p["balloon"]["landing_mode"].values()) - 1) < 1e-9


@pytest.mark.parametrize(
    "url,model",
    [
        ("/api/health", s.Health),
        ("/api/config", s.AppConfig),
        ("/api/nights?from=2025-10-01&to=2025-10-07", s.NightList),
        (f"/api/forecast?night={NIGHT}&max_cells=500", s.Forecast),
        ("/api/backtrack?lat=54.5&lon=25&time=2025-10-04T02:00:00Z&max_cells=500", s.Backtrack),
        (f"/api/drones?night={NIGHT}&max_cells=500", s.DroneHotspots),
        ("/api/validate?from=2025-09-01&to=2026-02-01", s.Validation),
        ("/api/finds", s.Finds),
    ],
)
def test_get_endpoints_match_contract(url, model):
    r = client.get(url)
    assert r.status_code == 200, r.text
    model.model_validate(r.json())


def test_forecast_is_deterministic_and_sparse():
    a = client.get(f"/api/forecast?night={NIGHT}&max_cells=500").json()
    b = client.get(f"/api/forecast?night={NIGHT}&max_cells=500").json()
    assert a["grid"] == b["grid"]
    assert len(a["grid"]["features"]) <= 500
    assert a["meta"]["source"] == "mock"
    lon, lat = a["grid"]["features"][0]["geometry"]["coordinates"][0][0]
    aoi = load_params()["aoi"]
    assert aoi["lon_min"] <= lon <= aoi["lon_max"] and aoi["lat_min"] <= lat <= aoi["lat_max"]


def test_observe_returns_conditioned_forecast():
    r = client.post("/api/observe?max_cells=500", json=OBS)
    assert r.status_code == 200
    f = s.Forecast.model_validate(r.json())
    assert f.conditioned_on is not None and f.conditioned_on.lat == 54.6


def test_patrols_default_units_beat_baseline():
    r = client.post("/api/patrols", json={"night": NIGHT})
    assert r.status_code == 200
    plan = s.PatrolPlan.model_validate(r.json())
    assert len(plan.positions.features) == load_params()["interception"]["n_patrols"]
    assert plan.expected_coverage >= plan.baseline_coverage


def test_patrols_custom_units():
    units = [{"id": "A", "lat": 54.3, "lon": 25.4}, {"id": "B", "lat": 54.7, "lon": 25.3}]
    r = client.post("/api/patrols", json={"night": NIGHT, "units": units, "observation": OBS})
    assert r.status_code == 200
    assert {f["properties"]["unit_id"] for f in r.json()["routes"]["features"]} == {"A", "B"}


@pytest.mark.parametrize(
    "method,url,body,code",
    [
        ("GET", "/api/forecast?night=2019-01-01", None, 404),
        ("GET", "/api/forecast?night=not-a-date", None, 422),
        ("GET", "/api/validate?from=2026-01-01&to=2025-01-01", None, 422),
        ("POST", "/api/patrols", {"night": NIGHT, "units": []}, 422),
        ("POST", "/api/patrols", {"night": NIGHT, "helper_time_min": [40, 10]}, 422),
    ],
)
def test_errors(method, url, body, code):
    assert client.request(method, url, json=body).status_code == code


def test_openapi_snapshot_up_to_date():
    from scripts.export_openapi import OUT, render

    assert OUT.exists(), "run: uv run python scripts/export_openapi.py"
    assert json.loads(OUT.read_text()) == json.loads(render()), (
        "API changed: run uv run python scripts/export_openapi.py"
    )
