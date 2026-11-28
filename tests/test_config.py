from core.config import load_params


def test_params_load():
    p = load_params()
    assert p["aoi"] == {"lon_min": 23.0, "lon_max": 27.5, "lat_min": 53.5, "lat_max": 56.5}
    assert abs(sum(m["weight"] for m in p["balloon"]["cruise_alt_km"]) - 1) < 1e-9
    lo, hi = p["balloon"]["flight"]["duration_h"]
    assert 0 < lo < hi
    assert (p["airport"]["lat"], p["airport"]["lon"], p["airport"]["buffer_km"]) == (
        54.6341, 25.2858, 10,
    )  # fmt: skip
    assert p["demo_nights"][0]["night"] == "2025-10-04"
