"""LandCoverService: map layer config + land-cover shares of a polygon.

Select with env LANDCOVER_BACKEND=mock|real (default mock).
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Literal, Protocol

import numpy as np
from shapely.geometry.base import BaseGeometry

from api.v1.services import BackendNotAvailable

CLASSES = ("forest", "agricultural", "wetland", "urban", "water", "other")
ATTRIBUTION = "© European Union, Copernicus Land Monitoring Service (CORINE Land Cover 2018)"

# CORINE level-3 codes grouped into our classes; colours follow the CLC palette
LEGEND = [
    {"class": "forest", "label": "Forest", "color": "#4DA64D", "clc_codes": [311, 312, 313]},
    {"class": "agricultural", "label": "Agricultural land", "color": "#FFE64D",
     "clc_codes": [211, 212, 213, 221, 222, 223, 231, 241, 242, 243, 244]},
    {"class": "wetland", "label": "Wetland", "color": "#A6A6FF",
     "clc_codes": [411, 412, 421, 422, 423]},
    {"class": "urban", "label": "Urban / built-up", "color": "#E6004D",
     "clc_codes": [111, 112, 121, 122, 123, 124, 131, 132, 133, 141, 142]},
    {"class": "water", "label": "Water", "color": "#00CCF2", "clc_codes": [511, 512, 521, 522, 523]},
    {"class": "other", "label": "Other (scrub, open land)", "color": "#CCF24D",
     "clc_codes": [321, 322, 323, 324, 331, 332, 333, 334, 335]},
]  # fmt: skip


class LandCoverService(Protocol):
    name: Literal["mock", "real"]

    def layer_config(self) -> dict:
        """Map layer for the frontend: {type, url, layers, attribution, legend, opacity, placeholder}."""
        ...

    def summary(self, polygon_lonlat: BaseGeometry) -> dict[str, float]:
        """Area shares by class (keys = CLASSES), summing to 1."""
        ...

    def class_at(self, lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
        """Class name per point (array of str)."""
        ...


class MockLandCoverService:
    name: Literal["mock"] = "mock"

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


@lru_cache(maxsize=2)
def _service(name: str) -> LandCoverService:
    if name == "mock":
        return MockLandCoverService()
    raise BackendNotAvailable(f"LANDCOVER_BACKEND={name!r} is not implemented yet (only 'mock')")


def landcover_backend() -> str:
    return os.environ.get("LANDCOVER_BACKEND", "mock")


def get_landcover_service() -> LandCoverService:
    return _service(landcover_backend())
