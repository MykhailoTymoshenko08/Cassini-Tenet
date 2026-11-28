"""Offline land-cover analysis, independent of the API.

Example::

    from core.landcover import classes_at, summary
    from shapely.geometry import box
    classes_at([25.1835, 25.279], [54.3695, 54.687])
    summary(box(25.17, 54.36, 25.20, 54.38))

Coordinates and polygons use longitude/latitude (EPSG:4326). Point lookups outside
coverage return ``other``; summaries ignore nodata and weight boundary cells by
their actual intersection area. An empty intersection raises ValueError here;
the API service handles failures by falling back to its mock.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
import rasterio
import shapely
from pyproj import Transformer
from rasterio.features import geometry_mask, rasterize
from rasterio.io import MemoryFile
from rasterio.transform import from_bounds
from rasterio.warp import Resampling, reproject
from rasterio.windows import Window
from rasterio.windows import from_bounds as window_from_bounds
from shapely.ops import transform

from core.config import ROOT, load_params

CLASSES = ("forest", "agricultural", "wetland", "urban", "water", "other")
DATASETS = ("CLC2018", "CLC2018_Zenodo", "CLC2018_AquaINFRA", "ESA_WorldCover_2021")
ZENODO_ATTRIBUTION = "data via Zenodo mirror, doi:10.5281/zenodo.13933243"


def dataset_attribution(source_dataset, attribution):
    if source_dataset == "CLC2018_Zenodo" and ZENODO_ATTRIBUTION not in attribution:
        return f"{attribution}; {ZENODO_ATTRIBUTION}"
    return attribution


def legend() -> list[dict]:
    return [
        {
            "class": name,
            "label": entry["label"],
            "color": entry["color"],
            "clc_codes": entry["clc_codes"],
        }
        for name, entry in load_params()["landcover"]["classes"].items()
    ]


def reclassify(values, source_dataset: str, nodata=None) -> np.ndarray:
    """Map native three-digit CLC or WorldCover codes to 1..6; nodata becomes 0.

    CLC downloads using ordinal 1..44 must first be decoded using their raster
    attribute table. Treating ordinal values as three-digit CLC codes is invalid.
    """
    a = np.asarray(values)
    result = np.full(a.shape, 6, dtype=np.uint8)
    key = "worldcover_codes" if source_dataset == "ESA_WorldCover_2021" else "clc_codes"
    if source_dataset not in DATASETS:
        raise ValueError(f"Unknown land-cover dataset: {source_dataset}")
    for entry in load_params()["landcover"]["classes"].values():
        result[np.isin(a, entry[key])] = entry["code"]
    invalid = ~np.isfinite(a) | (a == 0)
    if nodata is not None:
        invalid |= a == nodata
    result[invalid] = 0
    return result


def rgba(codes: np.ndarray) -> np.ndarray:
    palette = np.zeros((256, 4), dtype=np.uint8)
    for entry in load_params()["landcover"]["classes"].values():
        color = entry["color"].lstrip("#")
        palette[entry["code"]] = [int(color[i : i + 2], 16) for i in (0, 2, 4)] + [255]
    return palette[codes]


def png(codes: np.ndarray) -> bytes:
    colors = rgba(codes)
    with MemoryFile() as mem:
        with mem.open(
            driver="PNG", width=codes.shape[1], height=codes.shape[0], count=4, dtype="uint8"
        ) as dst:
            dst.write(colors.transpose(2, 0, 1))
        return mem.read()


class LandCoverRaster:
    """Immutable in-memory classified raster; safe for concurrent API reads."""

    def __init__(self, path: str | Path):
        with rasterio.open(path) as src:
            if src.count != 1 or src.dtypes[0] != "uint8" or src.nodata != 0:
                raise ValueError("Expected one uint8 land-cover band with nodata 0")
            if not src.crs or not src.crs.is_projected:
                raise ValueError("Land-cover raster must use a projected CRS with metre units")
            self.data = src.read(1)
            self.transform = src.transform
            self.crs = src.crs
            self.bounds = src.bounds
            self.tags = src.tags()
        if not np.isin(self.data, np.arange(7)).all():
            raise ValueError("Land-cover raster contains values outside 0..6")
        self.source_dataset = self.tags["source_dataset"]
        if self.source_dataset not in DATASETS:
            raise ValueError("Unsupported source_dataset tag")
        self.resolution_m = abs(self.transform.a)
        if not self.tags.get("attribution"):
            raise ValueError("Land-cover raster is missing its attribution tag")
        self.to_grid = Transformer.from_crs(4326, self.crs, always_xy=True)
        self.tile = lru_cache(maxsize=256)(self._tile)

    def codes_at(self, lons, lats) -> np.ndarray:
        lon, lat = np.broadcast_arrays(np.atleast_1d(lons), np.atleast_1d(lats))
        x, y = self.to_grid.transform(lon.astype(float), lat.astype(float))
        col, row = ~self.transform * (np.asarray(x), np.asarray(y))
        valid = (
            np.isfinite(row)
            & np.isfinite(col)
            & (row >= 0)
            & (col >= 0)
            & (row < self.data.shape[0])
            & (col < self.data.shape[1])
        )
        out = np.zeros(lon.shape, dtype=np.uint8)
        out[valid] = self.data[np.floor(row[valid]).astype(int), np.floor(col[valid]).astype(int)]
        return out

    def classes_at(self, lons, lats) -> list[str]:
        return np.asarray(("other", *CLASSES))[self.codes_at(lons, lats)].ravel().tolist()

    def is_urban(self, lons, lats) -> list[bool]:
        return (self.codes_at(lons, lats) == 4).ravel().tolist()

    def summary(self, polygon) -> dict[str, float]:
        g = transform(self.to_grid.transform, polygon)
        if g.is_empty or not g.is_valid or g.area <= 0:
            raise ValueError("Expected a valid polygon with positive area")
        raw = window_from_bounds(*g.bounds, transform=self.transform)
        left, top = max(0, int(np.floor(raw.col_off))), max(0, int(np.floor(raw.row_off)))
        right = min(self.data.shape[1], int(np.ceil(raw.col_off + raw.width)))
        bottom = min(self.data.shape[0], int(np.ceil(raw.row_off + raw.height)))
        if right <= left or bottom <= top:
            raise ValueError("Polygon outside land-cover coverage")
        window = Window(left, top, right - left, bottom - top)
        affine = rasterio.windows.transform(window, self.transform)
        data = self.data[top:bottom, left:right]
        inside = geometry_mask([g], data.shape, affine, invert=True)
        boundary = rasterize(
            [(g.boundary, 1)],
            out_shape=data.shape,
            transform=affine,
            all_touched=True,
            dtype="uint8",
        ).astype(bool)
        weights = inside.astype(float)
        rows, cols = np.nonzero(boundary & (data > 0))
        if rows.size:
            x, y = affine * (cols, rows)
            x2, y2 = affine * (cols + 1, rows + 1)
            cells = shapely.box(
                np.minimum(x, x2), np.minimum(y, y2), np.maximum(x, x2), np.maximum(y, y2)
            )
            weights[rows, cols] = shapely.area(shapely.intersection(cells, g)) / abs(
                affine.a * affine.e
            )
        counts = np.bincount(data.ravel(), weights=weights.ravel(), minlength=7)[1:7]
        if counts.sum() <= 0:
            raise ValueError("Polygon contains only land-cover nodata")
        return dict(zip(CLASSES, (counts / counts.sum()).tolist(), strict=True))

    def _tile(self, z: int, x: int, y: int) -> bytes:
        if not 7 <= z <= 14 or not (0 <= x < 2**z and 0 <= y < 2**z):
            raise ValueError("Expected zoom 7..14 and valid XYZ coordinates")
        half = 20037508.342789244
        span = 2 * half / 2**z
        left, top = -half + x * span, half - y * span
        dst = np.zeros((256, 256), dtype=np.uint8)
        reproject(
            self.data,
            dst,
            src_transform=self.transform,
            src_crs=self.crs,
            src_nodata=0,
            dst_transform=from_bounds(left, top - span, left + span, top, 256, 256),
            dst_crs="EPSG:3857",
            dst_nodata=0,
            resampling=Resampling.nearest,
        )
        return png(dst)


@lru_cache(maxsize=1)
def get_raster() -> LandCoverRaster:
    return LandCoverRaster(ROOT / load_params()["landcover"]["path"])


def classes_at(lons, lats) -> list[str]:
    return get_raster().classes_at(lons, lats)


def is_urban(lons, lats) -> list[bool]:
    """Built-up mask for future routing integration; does not modify routing."""
    return get_raster().is_urban(lons, lats)


def summary(polygon) -> dict[str, float]:
    return get_raster().summary(polygon)
