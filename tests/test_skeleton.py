from fastapi.testclient import TestClient

from api.main import app
from core.config import load_params

client = TestClient(app)


def test_params_load():
    p = load_params()
    assert p["aoi"]["lon_min"] == 22.5
    mix = p["balloon"]["cruise_alt_km"]
    assert abs(sum(m["weight"] for m in mix) - 1) < 1e-9
    assert abs(sum(p["balloon"]["landing_mode"].values()) - 1) < 1e-9


def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_stubs_return_501():
    assert client.get("/api/forecast", params={"night": "2025-10-04"}).status_code == 501
    assert client.get("/api/drones", params={"night": "2025-10-04"}).status_code == 501
    assert client.get(
        "/api/validate", params={"from": "2025-09-01", "to": "2025-12-31"}
    ).status_code == 501
