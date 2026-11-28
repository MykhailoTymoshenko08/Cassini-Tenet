"""Finds as GeoJSON and hit-rate validation of a simulation against them.

Metric (docs/context.md §10): share of finds inside the top-N forecast sectors
(2 km x 2 km, ranked by landing probability). Baseline: one deterministic trajectory
(the ensemble's weighted mean landing point) with a disc of the same area (N sectors).
Each find event counts once, whatever its balloon count.
"""

from __future__ import annotations

from dataclasses import asdict

import numpy as np

from api.v1.mocks.geocoding import geocode
from api.v1.services import geo
from api.v1.services.planner import block_sum
from api.v1.services.products import Products
from core.history.finds import Find

SECTOR_M = 2000.0
TOP_N = (20, 50)


def locate(f: Find) -> tuple[float, float] | None:
    """(lon, lat). TODO(real): real geocoder; today always the mock."""
    return geocode(f.municipalities, f.event_id, f.country, f.precision)


def finds_fc(finds: list[Find]) -> list[dict]:
    feats, seen = [], set()
    for i, f in enumerate(finds):
        fid = f.event_id if f.event_id not in seen else f"{f.event_id}#{i}"
        seen.add(fid)
        pos = locate(f)
        props = asdict(f)
        for k in ("night_of", "report_date"):
            props[k] = props[k].isoformat() if props[k] else None
        props["geocoded"] = False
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


def validate(pr: Products, finds: list[Find]) -> dict:
    ranks, sector = _sector_ranks(pr)
    g = pr.grid
    sector_km2 = (sector / 1000) ** 2
    ps = pr.particles
    bx, by = geo.xy(float(ps.weight @ ps.lon), float(ps.weight @ ps.lat))  # single trajectory
    radius = {n: np.sqrt(n * sector**2 / np.pi) for n in TOP_N}

    rows, base = [], {n: [] for n in TOP_N}
    for f in finds:
        pos = locate(f)
        rank = None
        if pos is not None:
            x, y = geo.xy(*pos)
            u, v = g.xy_to_uv(x, y)
            iu, iv = int((u - g.u0) // sector), int((v - g.v0) // sector)
            if 0 <= iv < ranks.shape[0] and 0 <= iu < ranks.shape[1] and ranks[iv, iu] > 0:
                rank = int(ranks[iv, iu])
            d = float(np.hypot(x - bx, y - by))
            for n in TOP_N:
                base[n].append(d <= radius[n])
        rows.append(
            {
                "event_id": f.event_id,
                "geocoded": False,
                "sector_rank": rank,
                "in_top20": rank is not None and rank <= 20,
                "in_top50": rank is not None and rank <= 50,
                "_located": pos is not None,
            }
        )
    located = [r for r in rows if r["_located"]]
    for r in rows:
        del r["_located"]
    return {
        "n_finds": len(rows),
        "n_located": len(located),
        "sector_km2": round(sector_km2, 3),
        "hit_rate_top20": _rate([r["in_top20"] for r in located]),
        "hit_rate_top50": _rate([r["in_top50"] for r in located]),
        "baseline_single_trajectory": {
            "hit_rate_top20": _rate(base[20]),
            "hit_rate_top50": _rate(base[50]),
        },
        "finds": rows,
    }
