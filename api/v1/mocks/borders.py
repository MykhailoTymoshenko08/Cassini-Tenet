"""Coarse Lithuania / Belarus outlines (~5 km accuracy) for mock stats.

TODO(real): replace with GISCO / Natural Earth boundaries cached under data/.
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np
import shapely
from shapely.geometry import Polygon

# LT-BY border, north (LV tripoint) to south-west (PL tripoint), [lon, lat]
LT_BY_BORDER = [
    (26.63, 55.67), (26.82, 55.30), (26.60, 55.12), (26.25, 54.98), (25.85, 54.85),
    (25.78, 54.58), (25.75, 54.40), (25.55, 54.30), (25.20, 54.20), (24.85, 54.10),
    (24.45, 54.03), (23.98, 54.00), (23.75, 53.93), (23.51, 53.95),
]  # fmt: skip

# Rest of Lithuania (PL border, then west and north through LV border), clipped loosely
_LT_REST = [
    (23.45, 54.15), (23.25, 54.27), (22.95, 54.35), (22.50, 54.35), (22.50, 56.40),
    (23.50, 56.38), (24.40, 56.30), (25.00, 56.17), (25.80, 56.10), (26.30, 55.85),
]  # fmt: skip

# Belarus beyond the border, closed far outside the AOI
_BY_REST = [(23.60, 53.70), (23.55, 53.40), (28.50, 53.40), (28.50, 56.00), (27.60, 55.80)]


@lru_cache(maxsize=1)
def lithuania() -> Polygon:
    return Polygon(LT_BY_BORDER + _LT_REST)


@lru_cache(maxsize=1)
def belarus() -> Polygon:
    return Polygon(LT_BY_BORDER + _BY_REST)


def in_lithuania(lon, lat) -> np.ndarray:
    return shapely.contains_xy(lithuania(), np.asarray(lon), np.asarray(lat))


def in_belarus(lon, lat) -> np.ndarray:
    return shapely.contains_xy(belarus(), np.asarray(lon), np.asarray(lat))
