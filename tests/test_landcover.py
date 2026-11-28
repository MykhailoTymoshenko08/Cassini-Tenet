"""Offline raster, API, reclassification and fallback behavior."""

import hashlib
import math
from pathlib import Path

import numpy as np
import pytest

from api.v1.services.model_adapter import backend_source
import rasterio
from fastapi.testclient import TestClient
from pyproj import Transformer
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from shapely.geometry import box
from shapely.ops import transform

from api.main import app
from api.v1.services import landcover as services
from core.config import ROOT, load_params
from core.landcover import CLASSES, LandCoverRaster, reclassify

TO_LL = Transformer.from_crs(3035, 4326, always_xy=True)


@pytest.fixture
def raster_path(tmp_path):
    grid = np.array(
        [[1, 1, 2, 2, 0, 0], [1, 3, 4, 2, 0, 6], [5, 5, 6, 6, 6, 6], [0, 0, 0, 0, 0, 0]],
        dtype=np.uint8,
    )
    x, y = Transformer.from_crs(4326, 3035, always_xy=True).transform(25.18, 54.37)
    path = tmp_path / "classes.tif"
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=6,
        height=4,
        count=1,
        dtype="uint8",
        crs="EPSG:3035",
        transform=from_origin(x, y, 100, 100),
        nodata=0,
    ) as dst:
        dst.write(grid, 1)
        dst.update_tags(source_dataset="CLC2018", attribution="EEA accounting layer test fixture")
    return path


@pytest.mark.parametrize(
    ("dataset", "codes", "expected"),
    [
        (
            "CLC2018",
            [0, 111, 142, 211, 244, 311, 313, 324, 321, 335, 411, 423, 511, 523, 999],
            [0, 4, 4, 2, 2, 1, 1, 1, 6, 6, 3, 3, 5, 5, 6],
        ),
        (
            "ESA_WorldCover_2021",
            [0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 100, 255],
            [0, 1, 6, 6, 2, 4, 6, 6, 5, 3, 3, 6, 6],
        ),
    ],
)
def test_reclassify(dataset, codes, expected):
    assert reclassify(codes, dataset).tolist() == expected
    assert reclassify([10, 255], dataset, nodata=255)[1] == 0


def test_summary_and_fractional_cells(raster_path):
    raster = LandCoverRaster(raster_path)
    result = raster.summary(transform(TO_LL.transform, box(*raster.bounds)))
    counts = np.bincount(raster.data.ravel(), minlength=7)[1:7]
    assert list(result) == list(CLASSES)
    assert sum(result.values()) == pytest.approx(1)
    assert list(result.values()) == pytest.approx(counts / counts.sum(), abs=1e-8)
    left, top = raster.transform * (0, 0)
    # Half a forest cell and one agricultural cell: area-weighted, not centre counts.
    result = raster.summary(transform(TO_LL.transform, box(left + 150, top - 100, left + 300, top)))
    assert result["forest"] == pytest.approx(1 / 3, abs=1e-7)
    assert result["agricultural"] == pytest.approx(2 / 3, abs=1e-7)
    # A polygon smaller than one pixel still has a valid class and full mass.
    result = raster.summary(transform(TO_LL.transform, box(left + 5, top - 10, left + 10, top - 5)))
    assert result["forest"] == pytest.approx(1)


def test_point_lookup_and_urban(raster_path):
    raster = LandCoverRaster(raster_path)
    x, y = raster.transform * (np.array([0.5, 2.5, 4.5]), np.array([0.5, 1.5, 0.5]))
    lons, lats = TO_LL.transform(x, y)
    assert raster.classes_at(lons, lats) == ["forest", "urban", "other"]
    assert raster.is_urban(lons, lats) == [False, True, False]
    assert raster.codes_at([0, float("nan")], [0, 54]).tolist() == [0, 0]
    assert (
        raster.classes_at(np.repeat(lons[1], 10000), np.repeat(lats[1], 10000)) == ["urban"] * 10000
    )


def use_service(monkeypatch, service):
    monkeypatch.setenv("LANDCOVER_BACKEND", "corine")
    monkeypatch.setattr(services, "_service", lambda name: service)
    return TestClient(app)


def test_layer_point_and_tiles(monkeypatch, raster_path):
    service = services.CorineLandCoverService(raster_path)
    client = use_service(monkeypatch, service)
    layer = client.get("/api/v1/layers/landcover").json()
    assert layer["type"] == "xyz" and not layer["placeholder"]
    assert layer["url"] == "http://testserver/api/v1/tiles/landcover/{z}/{x}/{y}.png"
    assert layer["source_dataset"] == "CLC2018" and layer["resolution_m"] == 100
    assert layer["meta"]["source"] == "model"
    assert [entry["color"] for entry in layer["legend"]] == [
        "#2E7D32",
        "#E6C84F",
        "#5DADE2",
        "#C0392B",
        "#1F5FBF",
        "#9E9E9E",
    ]
    x, y = service._raster.transform * (2.5, 1.5)
    lon, lat = TO_LL.transform(x, y)
    point = client.get("/api/v1/landcover/point", params={"lon": lon, "lat": lat}).json()
    assert point["class"] == "urban" and point["data_available"]
    assert point["source_dataset"] == "CLC2018"
    point = client.get("/api/v1/landcover/point?lon=0&lat=0").json()
    assert point["class"] is None and not point["data_available"]
    z = 14
    initial_tx = int((lon + 180) / 360 * 2**z)
    initial_ty = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * 2**z)
    for tx, ty, transparent in [(initial_tx, initial_ty, False), (0, 0, True)]:
        response = client.get(f"/api/v1/tiles/landcover/{z}/{tx}/{ty}.png")
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        assert response.content.startswith(b"\x89PNG\r\n\x1a\n")
        with MemoryFile(response.content) as mem, mem.open() as src:
            assert (src.width, src.height, src.count) == (256, 256, 4)
            alpha = src.read(4)
            assert (alpha.max() == 0) == transparent
        assert client.get(f"/api/v1/tiles/landcover/{z}/{tx}/{ty}.png").content == response.content
    assert client.get("/api/v1/tiles/landcover/6/1/1.png").status_code == 422
    assert client.get("/api/v1/tiles/landcover/14/16384/0.png").status_code == 422
    assert client.get("/api/v1/landcover/point?lat=91&lon=25").status_code == 422


def test_missing_or_broken_raster_falls_back(monkeypatch, tmp_path):
    for path in (tmp_path / "missing.tif", tmp_path / "broken.tif"):
        if path.name == "broken.tif":
            path.write_bytes(b"not a raster")
        service = services.CorineLandCoverService(path)
        client = use_service(monkeypatch, service)
        layer = client.get("/api/v1/layers/landcover").json()
        assert layer["meta"]["source"] == "mock" and layer["placeholder"]
        assert client.get("/api/v1/health").json()["landcover_backend"] == "mock"
        response = client.post("/api/v1/simulate", json={"night": "2025-10-04", "n_particles": 100})
        assert response.status_code == 200
        # land cover fell back to mock: a warning, while source stays the trajectory model's
        meta = response.json()["meta"]
        assert meta["source"] == backend_source()
        assert any("land-cover" in w for w in meta["warnings"])
        assert sum(response.json()["landcover_summary"].values()) == pytest.approx(1)
        assert (
            client.get("/api/v1/landcover/point?lat=54.687&lon=25.279").json()["source_dataset"]
            is None
        )
        assert client.get("/api/v1/tiles/landcover/7/0/0.png").status_code == 200


def test_runtime_failure_falls_back(monkeypatch, raster_path):
    service = services.CorineLandCoverService(raster_path)

    def fail(*args):
        raise OSError("simulated raster failure")

    monkeypatch.setattr(service._raster, "summary", fail)
    result = service.summary(box(25.17, 54.36, 25.19, 54.38))
    assert sum(result.values()) == pytest.approx(1)
    assert service.name == "corine"
    assert service.request_source == "mock"
    assert service._raster is not None


@pytest.mark.mock_only
def test_simulate_and_assimilate_use_raster(monkeypatch, tmp_path):
    x, y = Transformer.from_crs(4326, 3035, always_xy=True).transform(25, 55)
    path = tmp_path / "large_forest.tif"
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=6,
        height=6,
        count=1,
        dtype="uint8",
        crs="EPSG:3035",
        nodata=0,
        transform=from_origin(x - 300000, y + 300000, 100000, 100000),
    ) as dst:
        dst.write(np.ones((6, 6), dtype=np.uint8), 1)
        dst.update_tags(source_dataset="CLC2018", attribution="Synthetic all-forest fixture")
    service = services.CorineLandCoverService(path)
    client = use_service(monkeypatch, service)
    before = client.post("/api/v1/simulate", json={"night": "2025-10-04", "n_particles": 100})
    assert before.status_code == 200
    observation = load_params()["scenario"]["demo_observations"]["2025-10-04"]
    after = client.post(
        "/api/v1/assimilate",
        json={"simulation_id": before.json()["simulation_id"], "observation": observation},
    )
    assert after.status_code == 200
    expected = dict.fromkeys(CLASSES, 0.0)
    expected["forest"] = 1.0
    assert before.json()["landcover_summary"] == expected
    assert after.json()["landcover_summary"] == expected
    assert service.name == "corine"


@pytest.mark.parametrize("encoding", ["native", "ordinal"])
def test_build_local_native_raster(monkeypatch, raster_path, tmp_path, encoding):
    from scripts import build_landcover as builder

    with rasterio.open(raster_path) as src:
        data, profile = src.read(1), src.profile
        bbox = rasterio.warp.transform_bounds(src.crs, 4326, *src.bounds)
    native_path = tmp_path / "native.tif"
    native = np.asarray([0, 311, 211, 411, 111, 511, 321], dtype=np.uint16)[data]
    if encoding == "ordinal":
        codes = sorted(
            {
                c
                for item in load_params()["landcover"]["classes"].values()
                for c in item["clc_codes"]
            }
        )
        lookup = {0: 0, **{code: index for index, code in enumerate(codes, start=1)}}
        native = np.vectorize(lookup.__getitem__, otypes=[np.uint16])(native)
    profile["dtype"] = "uint16"
    with rasterio.open(native_path, "w", **profile) as dst:
        dst.write(native, 1)
    cfg = {
        **load_params(),
        "aoi": dict(zip(("lon_min", "lat_min", "lon_max", "lat_max"), bbox, strict=True)),
    }
    monkeypatch.setattr(builder, "load_params", lambda: cfg)
    monkeypatch.setattr(builder, "ROOT", tmp_path)
    output = tmp_path / "landcover.tif"
    report = builder.build(native_path, output)
    assert sum(report["class_shares"].values()) == pytest.approx(1)
    with rasterio.open(output) as src:
        assert src.tags(ns="IMAGE_STRUCTURE")["LAYOUT"] == "COG"
        assert src.nodata == 0 and src.dtypes == ("uint8",)
        assert src.crs.to_epsg() == 3035
        assert set(np.unique(src.read(1))) == set(range(7))
    assert Path(report["preview"]).exists()


def test_zenodo_cache_checksum(tmp_path):
    from scripts.build_landcover import zenodo_source

    raw = tmp_path / "clc.tif"
    raw.write_bytes(b"cached raster bytes")
    cfg = {
        "zenodo": {
            "url": "https://example.invalid/clc.tif",
            "sha256": hashlib.sha256(raw.read_bytes()).hexdigest(),
        }
    }
    assert zenodo_source(tmp_path, cfg) == raw
    raw.write_bytes(b"damaged cache")
    with pytest.raises(ValueError, match="SHA256 mismatch"):
        zenodo_source(tmp_path, cfg)


REAL_PATH = ROOT / load_params()["landcover"]["path"]


@pytest.mark.skipif(not REAL_PATH.exists(), reason="Build data/landcover/landcover_aoi.tif first")
def test_real_demo_points():
    raster = LandCoverRaster(REAL_PATH)
    assert raster.classes_at([25.1835, 25.279], [54.3695, 54.687]) == ["forest", "urban"]


def test_zenodo_build_records_mirror_in_metadata_and_layer(monkeypatch, raster_path, tmp_path):
    from core.landcover import ZENODO_ATTRIBUTION
    from scripts import build_landcover as builder

    with rasterio.open(raster_path) as src:
        profile = src.profile
        data = src.read(1)
        bounds = rasterio.warp.transform_bounds(src.crs, 4326, *src.bounds)
    raw = tmp_path / "raw.tif"
    profile["dtype"] = "uint16"
    with rasterio.open(raw, "w", **profile) as dst:
        dst.write(np.asarray([0, 311, 211, 411, 111, 511, 321], dtype=np.uint16)[data], 1)
    params = {
        **load_params(),
        "aoi": dict(zip(("lon_min", "lat_min", "lon_max", "lat_max"), bounds, strict=True)),
    }
    monkeypatch.setattr(builder, "load_params", lambda: params)
    monkeypatch.setattr(builder, "ROOT", tmp_path)
    output = tmp_path / "zenodo.tif"
    builder.build(raw, output, source_dataset="CLC2018_Zenodo")
    with rasterio.open(output) as src:
        assert ZENODO_ATTRIBUTION in src.tags()["attribution"]
        assert src.tags(ns="IMAGE_STRUCTURE")["LAYOUT"] == "COG"
    layer = services.CorineLandCoverService(output).layer_config()
    assert layer["attribution"].count(ZENODO_ATTRIBUTION) == 1
