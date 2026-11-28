"""Mock geocoding by municipality. Ignores `place`.

- One municipality: its centroid plus a deterministic jitter (up to 7 km district, 2 km city).
- Several (precision = district-set): centroid of the union of the municipalities, each
  approximated as a disc (no jitter). Unknown names in the set are skipped.
- No municipality, or precision = none: no position.

TODO(real): geocode `place` within `municipality` (OSM places, cached), use real municipality
polygons for district sets, and set geocoded=true.
"""

from __future__ import annotations

import unicodedata

import numpy as np
from shapely.geometry import Point
from shapely.ops import unary_union

from api.v1.mocks.trajectories import rng_for
from api.v1.services import geo

# Approximate centroids [lat, lon] (~5 km accuracy)
CENTROIDS_LT: dict[str, tuple[float, float]] = {
    "vilnius_city": (54.687, 25.280),
    "vilnius_district": (54.780, 25.330),
    "salcininkai_district": (54.330, 25.300),
    "varena_district": (54.170, 24.550),
    "trakai_district": (54.600, 24.850),
    "elektrenai": (54.750, 24.650),
    "svencionys_district": (55.100, 26.050),
    "ignalina_district": (55.350, 26.200),
    "druskininkai": (54.000, 23.950),
    "lazdijai_district": (54.200, 23.550),
    "alytus_city": (54.400, 24.050),
    "alytus_district": (54.350, 24.200),
    "kaunas_city": (54.900, 23.900),
    "utena_district": (55.500, 25.600),
    "zarasai_district": (55.700, 26.250),
    "moletai_district": (55.230, 25.420),
    "sirvintos_district": (55.050, 24.950),
    "ukmerge_district": (55.250, 24.750),
    "visaginas": (55.600, 26.430),
    "kaisiadorys_district": (54.860, 24.450),
    "jonava_district": (55.080, 24.280),
    "prienai_district": (54.600, 23.950),
    "birstonas": (54.600, 24.030),
    "panevezys_district": (55.750, 24.350),
    "kedainiai_district": (55.300, 23.950),
    "klaipeda_district": (55.750, 21.400),
}
CENTROIDS_LV: dict[str, tuple[float, float]] = {
    "augsdaugava": (55.800, 26.600),
    "kraslava": (55.850, 27.250),
    "daugavpils": (55.875, 26.536),
    "ludza": (56.450, 27.850),
}
CENTROIDS = {"LT": CENTROIDS_LT, "LV": CENTROIDS_LV}

# First word (ASCII, lower case; English or local form) -> municipality stem
STEMS_LT = {
    "vilnius": "vilnius", "vilniaus": "vilnius",
    "salcininkai": "salcininkai", "salcininku": "salcininkai",
    "varena": "varena", "varenos": "varena", "trakai": "trakai", "traku": "trakai",
    "elektrenai": "elektrenai", "elektrenu": "elektrenai",
    "svencionys": "svencionys", "svencioniu": "svencionys",
    "ignalina": "ignalina", "ignalinos": "ignalina",
    "druskininkai": "druskininkai", "druskininku": "druskininkai",
    "lazdijai": "lazdijai", "lazdiju": "lazdijai", "alytus": "alytus", "alytaus": "alytus",
    "kaunas": "kaunas", "kauno": "kaunas", "utena": "utena", "utenos": "utena",
    "zarasai": "zarasai", "zarasu": "zarasai", "moletai": "moletai", "moletu": "moletai",
    "sirvintos": "sirvintos", "sirvintu": "sirvintos", "ukmerge": "ukmerge", "ukmerges": "ukmerge",
    "visaginas": "visaginas", "visagino": "visaginas",
    "kaisiadorys": "kaisiadorys", "kaisiadoriu": "kaisiadorys",
    "jonava": "jonava", "jonavos": "jonava", "prienai": "prienai", "prienu": "prienai",
    "birstonas": "birstonas", "birstono": "birstonas",
    "panevezys": "panevezys", "panevezio": "panevezys",
    "kedainiai": "kedainiai", "kedainiu": "kedainiai",
    "klaipeda": "klaipeda", "klaipedos": "klaipeda",
}  # fmt: skip
STEMS_LV = {
    "augsdaugava": "augsdaugava", "augsdaugavas": "augsdaugava",
    "kraslava": "kraslava", "kraslavas": "kraslava",
    "daugavpils": "daugavpils", "ludza": "ludza", "ludzas": "ludza",
}  # fmt: skip
STEMS = {"LT": STEMS_LT, "LV": STEMS_LV}

DISTRICT_WORDS = {"district", "r", "raj", "rajonas", "rajono", "rural"}
CITY_WORDS = {"city", "m", "miestas", "miesto", "town"}
JITTER_KM = {"district": 7.0, "city": 2.0, "plain": 4.0}
DISC_KM = {"district": 20.0, "city": 6.0, "plain": 15.0}  # union approximation for sets


def _fold(s: str) -> list[str]:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return [w for w in "".join(c if c.isalnum() else " " for c in s).split() if w]


def match_municipality(name: str | None, country: str = "LT") -> tuple[str, str] | None:
    """'Vilniaus r.' -> ('vilnius_district', 'district'); unknown -> None."""
    if not name or country not in CENTROIDS:
        return None
    table, stems = CENTROIDS[country], STEMS[country]
    words = _fold(name)
    if not words or words[0] not in stems:
        return None
    stem = stems[words[0]]
    rest = set(words[1:])
    for kind, vocab in (("district", DISTRICT_WORDS), ("city", CITY_WORDS)):
        if rest & vocab and f"{stem}_{kind}" in table:
            return f"{stem}_{kind}", kind
    for key in (stem, f"{stem}_district", f"{stem}_city"):  # bare name / "municipality"
        if key in table:
            return key, "plain"
    return None


def _xy(country: str, key: str) -> tuple[float, float]:
    lat, lon = CENTROIDS[country][key]
    x, y = geo.xy(lon, lat)
    return float(x), float(y)


def municipality_area(municipalities: list[str], country: str = "LT"):
    """Metric (EPSG:3346) polygon: union of the mock municipality discs; None if none known.

    TODO(real): GISCO / OSM municipality polygons.
    """
    matches = [m for m in (match_municipality(n, country) for n in municipalities) if m]
    if not matches:
        return None
    return unary_union([Point(_xy(country, k)).buffer(DISC_KM[kind] * 1000) for k, kind in matches])


def geocode(
    municipalities: list[str], event_id: str, country: str = "LT", precision: str = "district"
) -> tuple[float, float] | None:
    """(lon, lat) or None (no municipality, precision 'none', or no known name)."""
    if precision == "none" or not municipalities:
        return None
    matches = [m for m in (match_municipality(n, country) for n in municipalities) if m]
    if not matches:
        return None
    if len(municipalities) > 1:
        union = unary_union(
            [Point(_xy(country, k)).buffer(DISC_KM[kind] * 1000) for k, kind in matches]
        )
        c = union.centroid
        lo, la = geo.lonlat(c.x, c.y)
        return float(lo), float(la)
    key, kind = matches[0]
    x, y = _xy(country, key)
    r = rng_for("geocode", event_id, key)
    radius = JITTER_KM[kind] * 1000 * np.sqrt(r.random())  # uniform in a disc
    ang = r.uniform(0, 2 * np.pi)
    lo, la = geo.lonlat(x + radius * np.cos(ang), y + radius * np.sin(ang))
    return float(lo), float(la)
