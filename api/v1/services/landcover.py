"""LandCoverService: map layer config + land-cover shares of a polygon.

Select with env LANDCOVER_BACKEND=mock|corine (default mock).
"""

from __future__ import annotations

import logging
import os
from contextvars import ContextVar
from functools import lru_cache
from typing import Literal, Protocol

import numpy as np
from shapely.geometry.base import BaseGeometry

from api.v1.services import BackendNotAvailable
from core.config import ROOT, load_params
from core.landcover import LandCoverRaster, dataset_attribution, legend, png

CLASSES = ("forest", "agricultural", "wetland", "urban", "water", "other")
ATTRIBUTION = "© European Union, Copernicus Land Monitoring Service (CORINE Land Cover 2018)"

# CORINE level-3 groups and the shared six-class display palette live in params.yaml.
LEGEND = legend()


class LandCoverService(Protocol):
    name: Literal["mock", "real", "corine"]

    def layer_config(self) -> dict:
        """Map layer for the frontend: {type, url, layers, attribution, legend, opacity, placeholder}."""
        ...

    def summary(self, polygon_lonlat: BaseGeometry) -> dict[str, float]:
        """Area shares by class (keys = CLASSES), summing to 1."""
        ...

    def class_at(self, lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
        """Class name per point (array of str)."""
        ...

    def classes_at(self, lons, lats) -> list[str]: ...

    def is_urban(self, lons, lats) -> list[bool]: ...

    def point(self, lon: float, lat: float) -> dict: ...

    def tile(self, z: int, x: int, y: int) -> bytes: ...


class MockLandCoverService:
    name: Literal["mock"] = "mock"
    request_source = "mock"

    def layer_config(self) -> dict:
        # TODO(real): CORINE CLC2018 WMS (EEA discomap) or our own XYZ tiles in LKS-94 -> 3857
        return {
            "type": "wms",
            "url": "https://example.invalid/TODO-real-corine-wms",
            "layers": "TODO_CLC2018",
            "attribution": ATTRIBUTION,
            "legend": LEGEND,
            "opacity": 0.55,
            "placeholder": True,
        }

    def class_at(self, lon, lat):
        from api.v1.mocks.landcover import class_at

        return class_at(lon, lat)

    def summary(self, polygon_lonlat):
        from api.v1.mocks.landcover import summary

        return summary(polygon_lonlat)

    def classes_at(self, lons, lats):
        return self.class_at(lons, lats).tolist()

    def is_urban(self, lons, lats):
        return (self.class_at(lons, lats) == "urban").tolist()

    def point(self, lon, lat):
        return {
            "lat": lat,
            "lon": lon,
            "class": self.classes_at([lon], [lat])[0],
            "source_dataset": None,
            "data_available": False,
        }

    def tile(self, z, x, y):
        return transparent_tile()


@lru_cache(maxsize=1)
def transparent_tile() -> bytes:
    return png(np.zeros((256, 256), dtype=np.uint8))


class CorineLandCoverService:
    """Offline CLC/WorldCover adapter; read failures affect only the current request.

    ``classes_at(lons, lats)`` and ``is_urban(lons, lats)`` accept vector inputs.
    Routing can consume the latter later; this adapter does not change routing.
    """

    def __init__(self, path=None):
        self._mock = MockLandCoverService()
        self._request_fallback = ContextVar(f"landcover_fallback_{id(self)}", default=False)
        self._raster = None
        try:
            self._raster = LandCoverRaster(path or ROOT / load_params()["landcover"]["path"])
        except Exception:
            logging.getLogger(__name__).warning(
                "Land-cover raster unavailable; using mock", exc_info=True
            )

    @property
    def name(self):
        return "corine" if self._raster is not None else "mock"

    def begin_request(self):
        self._request_fallback.set(False)

    @property
    def request_source(self):
        return "mock" if self._raster is None or self._request_fallback.get() else "corine"

    def _call(self, method, *args):
        if self._raster is not None:
            try:
                return getattr(self._raster, method)(*args)
            except Exception:
                logging.getLogger(__name__).exception("Land-cover read failed; using mock")
                self._request_fallback.set(True)
        return getattr(self._mock, method)(*args)

    def layer_config(self):
        if self._raster is None:
            return self._mock.layer_config()
        cfg = load_params()["landcover"]
        raster = self._raster
        result = {
            "type": "xyz",
            "url": "/api/v1/tiles/landcover/{z}/{x}/{y}.png",
            "layers": None,
            "attribution": dataset_attribution(raster.source_dataset, raster.tags["attribution"]),
            "legend": legend(),
            "opacity": cfg["opacity"],
            "placeholder": False,
            "source_dataset": raster.source_dataset,
            "resolution_m": raster.resolution_m,
        }
        if cfg.get("alternatives"):
            result["alternatives"] = cfg["alternatives"]
        return result

    def summary(self, polygon_lonlat):
        return self._call("summary", polygon_lonlat)

    def classes_at(self, lons, lats):
        return self._call("classes_at", lons, lats)

    def class_at(self, lon, lat):
        return np.asarray(self.classes_at(lon, lat))

    def is_urban(self, lons, lats):
        return self._call("is_urban", lons, lats)

    def tile(self, z, x, y):
        return self._call("tile", z, x, y)

    def point(self, lon, lat):
        classes = self.classes_at([lon], [lat])
        if self._raster is None or self._request_fallback.get():
            return self._mock.point(lon, lat)
        code = int(self._raster.codes_at([lon], [lat])[0])
        return {
            "lat": lat,
            "lon": lon,
            "class": classes[0] if code else None,
            "source_dataset": self._raster.source_dataset,
            "data_available": bool(code),
        }


@lru_cache(maxsize=2)
def _service(name: str) -> LandCoverService:
    if name == "mock":
        return MockLandCoverService()
    if name == "corine":
        return CorineLandCoverService()
    raise BackendNotAvailable(f"LANDCOVER_BACKEND={name!r} is not implemented yet (only 'mock')")


def landcover_backend() -> str:
    return os.environ.get("LANDCOVER_BACKEND", "mock")


def get_landcover_service() -> LandCoverService:
    service = _service(landcover_backend())
    if isinstance(service, CorineLandCoverService):
        service.begin_request()
    return service


def landcover_warnings(lc) -> list[str]:
    """land-cover provenance goes into meta.warnings, never into meta.source (that is the
    trajectory model's provenance)."""
    if lc.request_source == "mock":
        return ["land-cover shares use mock classes (no CORINE raster on this server)"]
    return []
