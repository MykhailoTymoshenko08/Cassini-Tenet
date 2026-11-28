"""Finds as GeoJSON and validation of a simulation against them.

Hit rate (docs/context.md §10): share of finds inside the top-N forecast sectors
(2 km x 2 km, ranked by landing probability). Baseline: one deterministic trajectory
(the ensemble's weighted mean landing point) with a disc of the same area (N sectors).
Each find event counts once, whatever its balloon count.

- legacy fields: all finds of the night (optionally filtered by type), as points;
- `scored`: only finds that are real landing points with usable precision;
- `district_lift`: district / district-set finds scored against the municipality area,
  without pretending they are points.

Field reports (POST /finds) are `FieldFind`s: same fields as a CSV row plus the reported
position, so they flow through the same feature, validation and filter code.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

import numpy as np
import shapely
from shapely.geometry import box

from api.v1.mocks.borders import lithuania
from api.v1.mocks.geocoding import geocode, municipality_area
from api.v1.services import geo
from api.v1.services.planner import block_sum
from api.v1.services.products import Products
from core.config import load_params
from core.history.finds import Find

SECTOR_M = 2000.0
TOP_N = (20, 50)
SCORED_PRECISIONS = ("point", "village", "district")
LIFT_PRECISIONS = ("district", "district-set")


@dataclass
class FieldFind(Find):
    """A field report: a Find with the reported position and the field-report properties."""

    lon: float = 0.0
    lat: float = 0.0
    extra: dict = field(default_factory=dict)  # origin, position_source, accuracy_m, ...


HISTORICAL_EXTRA = {
    "origin": "historical",
    "position_source": None,
    "accuracy_m": None,
    "backtrack_id": None,
    "position_note": None,
    "synthetic": False,
}


def locate(f: Find) -> tuple[float, float] | None:
    """(lon, lat). Field reports: the reported point. CSV rows: mock geocoder (TODO(real))."""
    if isinstance(f, FieldFind):
        return f.lon, f.lat
    return geocode(f.municipalities, f.event_id, f.country, f.precision)


def is_geocoded(f: Find) -> bool:
    """`geocoded` keeps its meaning: false = the position is a mock, not the place."""
    return isinstance(f, FieldFind)


def in_aoi(pos: tuple[float, float] | None) -> bool:
    if pos is None:
        return False
    a = load_params()["aoi"]
    return a["lon_min"] <= pos[0] <= a["lon_max"] and a["lat_min"] <= pos[1] <= a["lat_max"]


def finds_fc(finds: list[Find]) -> list[dict]:
    feats, seen = [], set()
    for i, f in enumerate(finds):
        fid = f.event_id if f.event_id not in seen else f"{f.event_id}#{i}"
        seen.add(fid)
        pos = locate(f)
        props = asdict(f)
        extra = props.pop("extra", None) or HISTORICAL_EXTRA
        props.pop("lon", None)
        props.pop("lat", None)
        for k in ("night_of", "report_date"):
            props[k] = props[k].isoformat() if props[k] else None
        props["geocoded"] = is_geocoded(f)
        props["in_aoi"] = in_aoi(pos)
        props.update(extra)
        geom = None if pos is None else {"type": "Point", "coordinates": geo.point_coords(*pos)}
        feats.append({"type": "Feature", "id": fid, "geometry": geom, "properties": props})
    return feats


def _sector_ranks(pr: Products):
    """Rank grid of SECTOR_M sectors (1 = highest mass; 0 = zero mass) and block size."""
    g = pr.grid
    b = max(1, round(SECTOR_M / g.cell_m))
    m = block_sum(g.mass, b)
    order = np.argsort(m.ravel())[::-1]
    ranks = np.zeros(m.size, int)
    ranks[order] = np.arange(1, m.size + 1)
    ranks[m.ravel() <= 0] = 0
    return ranks.reshape(m.shape), g.cell_m * b


def _rate(hits: list[bool]) -> float | None:
    return round(sum(hits) / len(hits), 4) if hits else None


class _Scorer:
    """Sector ranks of one simulation + the single-trajectory baseline."""

    def __init__(self, pr: Products):
        self.pr = pr
        self.ranks, self.sector = _sector_ranks(pr)
        ps = pr.particles
        self.bx, self.by = geo.xy(float(ps.weight @ ps.lon), float(ps.weight @ ps.lat))
        self.radius = {n: np.sqrt(n * self.sector**2 / np.pi) for n in TOP_N}

    def score(self, pos: tuple[float, float]) -> tuple[int | None, dict[int, bool]]:
        """(sector rank or None, {N: baseline hit})."""
        g = self.pr.grid
        x, y = geo.xy(*pos)
        u, v = g.xy_to_uv(x, y)
        iu, iv = int((u - g.u0) // self.sector), int((v - g.v0) // self.sector)
        r = self.ranks
        rank = None
        if 0 <= iv < r.shape[0] and 0 <= iu < r.shape[1] and r[iv, iu] > 0:
            rank = int(r[iv, iu])
        d = float(np.hypot(x - self.bx, y - self.by))
        return rank, {n: d <= self.radius[n] for n in TOP_N}


def _legacy(sc: _Scorer, finds: list[Find]) -> dict:
    rows, base = [], {n: [] for n in TOP_N}
    located = []
    for f in finds:
        pos = locate(f)
        rank = None
        if pos is not None:
            rank, b = sc.score(pos)
            for n in TOP_N:
                base[n].append(b[n])
        row = {
            "event_id": f.event_id,
            "geocoded": is_geocoded(f),
            "sector_rank": rank,
            "in_top20": rank is not None and rank <= 20,
            "in_top50": rank is not None and rank <= 50,
        }
        rows.append(row)
        if pos is not None:
            located.append(row)
    return {
        "n_finds": len(rows),
        "n_located": len(located),
        "hit_rate_top20": _rate([r["in_top20"] for r in located]),
        "hit_rate_top50": _rate([r["in_top50"] for r in located]),
        "baseline_single_trajectory": {
            "hit_rate_top20": _rate(base[20]),
            "hit_rate_top50": _rate(base[50]),
        },
        "finds": rows,
    }


def is_scored(f: Find, pos: tuple[float, float] | None) -> bool:
    return (
        f.type == "balloon"
        and f.country == "LT"
        and f.precision in SCORED_PRECISIONS
        and pos is not None
        and in_aoi(pos)
    )


def _scored(sc: _Scorer, finds: list[Find]) -> dict:
    used, hits, base = [], {n: [] for n in TOP_N}, {n: [] for n in TOP_N}
    for f in finds:
        pos = locate(f)
        if not is_scored(f, pos):
            continue
        rank, b = sc.score(pos)
        used.append(f.event_id)
        for n in TOP_N:
            hits[n].append(rank is not None and rank <= n)
            base[n].append(b[n])
    return {
        "n_finds": len(used),
        "hit_rate_top20": _rate(hits[20]),
        "hit_rate_top50": _rate(hits[50]),
        "baseline_single_trajectory_top20": _rate(base[20]),
        "baseline_single_trajectory_top50": _rate(base[50]),
        "finds_used": used,
    }


def _reference_area():
    """Lithuania inside the AOI (metric): the 'uniform forecast' area for the lift."""
    a = load_params()["aoi"]
    aoi = box(a["lon_min"], a["lat_min"], a["lon_max"], a["lat_max"])
    return geo.geom_to_metric(lithuania().intersection(aoi))


def _district_lift(pr: Products, finds: list[Find]) -> dict:
    ref = _reference_area()
    ps = pr.particles
    x, y = geo.xy(ps.lon, ps.lat)
    entries = []
    for f in finds:
        if f.type != "balloon" or f.precision not in LIFT_PRECISIONS:
            continue
        area = municipality_area(f.municipalities, f.country)
        if area is None:
            continue
        share = area.intersection(ref).area / ref.area
        if share <= 0:
            continue
        p_mass = float(ps.weight @ shapely.contains_xy(area, x, y).astype(float))
        entries.append(
            {
                "event_id": f.event_id,
                "municipalities": f.municipalities,
                "p_mass": round(p_mass, 6),
                "area_share": round(share, 6),
                "lift": round(p_mass / share, 3),
            }
        )
    lifts = [e["lift"] for e in entries]
    return {
        "n_entries": len(lifts),
        "share_lift_gt1": round(sum(v > 1 for v in lifts) / len(lifts), 4) if lifts else None,
        "median_lift": round(float(np.median(lifts)), 3) if lifts else None,
        "mean_lift": round(float(np.mean(lifts)), 3) if lifts else None,
        "finds": entries,
    }


def validate(pr: Products, finds: list[Find], types: list[str] | None = None) -> dict:
    """`types` filters only the legacy fields; `scored` and `district_lift` have fixed rules."""
    sc = _Scorer(pr)
    legacy_finds = finds if types is None else [f for f in finds if f.type in types]
    return {
        **_legacy(sc, legacy_finds),
        "sector_km2": round((sc.sector / 1000) ** 2, 3),
        "scored": _scored(sc, finds),
        "district_lift": _district_lift(pr, finds),
    }
