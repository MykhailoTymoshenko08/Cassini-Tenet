"""model.backtrack.backtrack_find: dict / geojson entry point for POST /finds (needs ERA5)."""

import json
import time
from pathlib import Path

import pytest

ERA5 = Path(__file__).resolve().parents[1] / "data" / "era5"
pytestmark = pytest.mark.skipif(not (ERA5 / "era5_pl_20251004.nc").exists(),
                                reason="needs ERA5 in data/era5 (model/scripts/download_era5.py)")

FIND = {"lon": 25.28, "lat": 54.63, "time": "2025-10-04T21:00:00Z"}


@pytest.fixture(scope="module")
def bt():
    from model.backtrack import backtrack_find
    from model.wind import get_wind_field

    get_wind_field()  # era5 load is not part of the timing
    t0 = time.perf_counter()
    res = backtrack_find(FIND, n=800, seed=42)
    return res, time.perf_counter() - t0


def test_shape_and_meta(bt):
    res, sec = bt
    assert sec < 5.0  # laptop target for n = 800
    assert set(res) == {"launch_heatmap", "launch_contours", "launch_centroid", "tracks_sample", "meta"}
    m = res["meta"]
    assert m["n"] == 800 and m["n_in_belarus"] > 50
    assert m["n_in_belarus"] + m["n_lost"] + m["n_elsewhere"] == m["n"]
    json.dumps(res)  # json-serialisable as returned


def test_geojson(bt):
    from shapely.geometry import Point, shape

    from model.simulate import _countries

    res, _ = bt
    pts = res["launch_heatmap"]["features"]
    assert len(pts) == res["meta"]["n_in_belarus"]
    assert all(f["geometry"]["type"] == "Point" and "w" in f["properties"] for f in pts)
    assert abs(sum(f["properties"]["w"] for f in pts) - 1) < 1e-3
    blr = _countries()["BLR"]
    assert all(blr.buffer(0.01).contains(Point(f["geometry"]["coordinates"])) for f in pts)  # [lon, lat]
    feats = res["launch_contours"]["features"]
    assert sorted(f["properties"]["level"] for f in feats) == [50, 80]
    g50, g80 = (shape(f["geometry"]) for f in sorted(feats, key=lambda f: f["properties"]["level"]))
    assert g50.is_valid and g80.is_valid and g50.area <= g80.area
    c = res["launch_centroid"]
    assert blr.buffer(0.05).contains(Point(c["lon"], c["lat"]))
    assert len(res["tracks_sample"]) == 30
    tr = res["tracks_sample"][0]
    assert abs(tr[0][0] - FIND["lon"]) < 0.05 and abs(tr[0][1] - FIND["lat"]) < 0.05  # starts at the find


def test_deterministic():
    from model.backtrack import backtrack_find

    a = backtrack_find(FIND, n=300, seed=7)
    b = backtrack_find(FIND, n=300, seed=7)
    assert a["meta"] == {**b["meta"], "runtime_s": a["meta"]["runtime_s"]}
    assert a["launch_centroid"] == b["launch_centroid"]


def test_no_time_samples_the_night():
    from model.backtrack import backtrack_find

    res = backtrack_find({"lon": 25.28, "lat": 54.63, "time": None}, n=300, seed=1)
    m = res["meta"]
    assert m["night"] == "2025-10-04" and m["n_in_belarus"] > 0
    assert m["landing_window"] == ["2025-10-04T14:00:00Z", "2025-10-05T01:00:00Z"]  # 17:00-04:00 local


def test_outside_region_and_time_do_not_crash():
    from model.backtrack import backtrack_find

    far = backtrack_find({"lon": 30.5, "lat": 58.0, "time": "2025-10-04T21:00:00Z"}, n=100)
    assert far["meta"]["n_lost"] == 100 and far["launch_contours"]["features"] == [] and far["meta"]["warning"]
    old = backtrack_find({"lon": 25.28, "lat": 54.63, "time": "2024-01-10T21:00:00Z"}, n=100)
    assert old["meta"]["n_in_belarus"] == 0 and old["meta"]["warning"]
    # near the region edge most particles leave the era5 box: counted, not raised
    edge = backtrack_find({"lon": 23.05, "lat": 56.4, "time": "2025-10-04T21:00:00Z"}, n=200)
    assert edge["meta"]["n_lost"] + edge["meta"]["n_in_belarus"] + edge["meta"].get("n_elsewhere", 0) == 200
