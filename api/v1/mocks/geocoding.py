"""Mock geocoding: municipality centroid + deterministic jitter. Ignores `place`.

TODO(real): geocode `place` within `municipality` (Nominatim / OSM places, cached), set
geocoded=true.
"""

from __future__ import annotations

import unicodedata

import numpy as np

from api.v1.mocks.trajectories import rng_for
from api.v1.services import geo

# Approximate centroids [lat, lon] of municipalities near the Belarus border (~5 km accuracy)
CENTROIDS: dict[str, tuple[float, float]] = {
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
}

# First word (ASCII, lower case; English or Lithuanian form) -> municipality stem
STEMS = {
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
}  # fmt: skip
DISTRICT_WORDS = {"district", "r", "raj", "rajonas", "rajono", "rural"}
CITY_WORDS = {"city", "m", "miestas", "miesto", "town"}
JITTER_KM = {"district": 7.0, "city": 2.0, "plain": 4.0}


def _fold(s: str) -> list[str]:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return [w for w in "".join(c if c.isalnum() else " " for c in s).split() if w]


def match_municipality(name: str | None) -> tuple[str, str] | None:
    """'Vilniaus r.' -> ('vilnius_district', 'district'); unknown -> None."""
    if not name:
        return None
    words = _fold(name)
    if not words or words[0] not in STEMS:
        return None
    stem = STEMS[words[0]]
    rest = set(words[1:])
    for kind, vocab in (("district", DISTRICT_WORDS), ("city", CITY_WORDS)):
        if rest & vocab and f"{stem}_{kind}" in CENTROIDS:
            return f"{stem}_{kind}", kind
    for key in (stem, f"{stem}_district", f"{stem}_city"):  # bare name
        if key in CENTROIDS:
            return key, "plain"
    return None


def geocode(municipality: str | None, event_id: str) -> tuple[float, float] | None:
    """(lon, lat) or None when the municipality is unknown."""
    m = match_municipality(municipality)
    if m is None:
        return None
    key, kind = m
    lat, lon = CENTROIDS[key]
    r = rng_for("geocode", event_id, key)
    radius = JITTER_KM[kind] * 1000 * np.sqrt(r.random())  # uniform in a disc
    ang = r.uniform(0, 2 * np.pi)
    x, y = geo.xy(lon, lat)
    lo, la = geo.lonlat(x + radius * np.cos(ang), y + radius * np.sin(ang))
    return float(lo), float(la)
