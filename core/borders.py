"""Offline LT boundary used by routing, including its 100 m operational buffer.

The bundled geometry is the unchanged OSM/Nominatim boundary used by the graph
builder. The compressed GeoJSON retains its source attribution. No network calls.
"""

import gzip
import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import shapely
from pyproj import Transformer
from shapely.geometry import shape

from core.config import load_params


@lru_cache(maxsize=1)
def lithuania_buffer():
    path = Path(__file__).parent / "resources/lithuania.geojson.gz"
    obj = json.loads(gzip.decompress(path.read_bytes()))
    polygon = shapely.union_all([shape(f["geometry"]) for f in obj["features"]])
    polygon = to_metric(polygon).buffer(100)
    shapely.prepare(polygon)
    return polygon


@lru_cache(maxsize=1)
def transformer():
    return Transformer.from_crs(4326, load_params()["crs"]["metric"], always_xy=True)


def to_metric(geometry):
    return shapely.transform(geometry, transformer().transform, interleaved=False)


def inside_lithuania(lons, lats):
    x, y = transformer().transform(np.asarray(lons, float), np.asarray(lats, float))
    return shapely.intersects_xy(lithuania_buffer(), x, y)


def covers_geometry(geometry):
    return bool(lithuania_buffer().covers(to_metric(geometry)))
