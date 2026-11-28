"""download natural earth 10m countries, extract lt + by, compute shared border line."""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path

import geopandas as gpd
import requests
from shapely.ops import linemerge

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from model import config as cfg  # noqa: E402

NE_URL = "https://naciscdn.org/naturalearth/10m/cultural/ne_10m_admin_0_countries.zip"
TOWNS_URL = "https://naciscdn.org/naturalearth/10m/cultural/ne_10m_populated_places_simple.zip"


def main() -> int:
    raw_dir = cfg.BORDERS_DIR / "ne_10m_admin_0_countries"
    zip_path = cfg.BORDERS_DIR / "ne_10m_admin_0_countries.zip"
    cfg.BORDERS_DIR.mkdir(parents=True, exist_ok=True)

    if not zip_path.exists() or zip_path.stat().st_size == 0:
        print(f"downloading {NE_URL}")
        r = requests.get(NE_URL, timeout=120, headers={"User-Agent": "driftwatch-ml/0.1"})
        r.raise_for_status()
        zip_path.write_bytes(r.content)
    print(f"zip: {zip_path} ({zip_path.stat().st_size / 1e6:.2f} MB)")

    raw_dir.mkdir(exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(raw_dir)

    world = gpd.read_file(raw_dir / "ne_10m_admin_0_countries.shp")
    # iso_a3 is sometimes -99 in ne; fall back to adm0_a3
    code = world["ISO_A3"].where(world["ISO_A3"] != "-99", world["ADM0_A3"])
    sel = world[code.isin(["LTU", "BLR"])].copy()
    sel["iso_a3"] = code[sel.index]
    sel = sel[["iso_a3", "NAME", "geometry"]].rename(columns={"NAME": "name"})
    if set(sel["iso_a3"]) != {"LTU", "BLR"}:
        print(f"error: expected LTU and BLR, got {sorted(sel['iso_a3'])}")
        return 1

    out_poly = cfg.BORDERS_DIR / "lt_by.geojson"
    sel.to_crs("EPSG:4326").to_file(out_poly, driver="GeoJSON")
    print(f"wrote {out_poly}")

    lt = sel.loc[sel["iso_a3"] == "LTU", "geometry"].iloc[0]
    by = sel.loc[sel["iso_a3"] == "BLR", "geometry"].iloc[0]
    shared = lt.boundary.intersection(by.boundary)
    # keep only line parts, then merge into as few lines as possible
    parts = [g for g in getattr(shared, "geoms", [shared]) if g.geom_type in ("LineString", "MultiLineString")]
    line = linemerge(parts) if parts else shared

    border = gpd.GeoDataFrame({"name": ["LT-BY border"]}, geometry=[line], crs="EPSG:4326")
    out_line = cfg.BORDERS_DIR / "lt_by_border.geojson"
    border.to_file(out_line, driver="GeoJSON")

    length_km = border.to_crs(cfg.AREA_CRS).length.iloc[0] / 1000
    n_parts = len(getattr(line, "geoms", [line]))
    print(f"wrote {out_line}: {line.geom_type}, {n_parts} part(s), shared type {shared.geom_type}")
    print(f"border length ({cfg.AREA_CRS}): {length_km:.1f} km")
    # official length ~679 km; ne 10m is generalized and drops river meanders, giving ~480 km
    if 600 <= length_km <= 750:
        print("sanity: OK (matches official ~650-700 km)")
    elif 450 <= length_km < 600:
        print("sanity: OK for ne 10m (generalized; official ~679 km incl. meanders)")
    else:
        print("sanity: WARN, unexpected length, check geometry")
    return 0 if fetch_towns() else 1


def fetch_towns() -> bool:
    """natural earth populated places, lt + by only -> data/borders/towns_lt_by.geojson."""
    zip_path = cfg.BORDERS_DIR / "ne_10m_populated_places_simple.zip"
    raw_dir = cfg.BORDERS_DIR / "ne_10m_populated_places_simple"
    if not zip_path.exists() or zip_path.stat().st_size == 0:
        print(f"downloading {TOWNS_URL}")
        r = requests.get(TOWNS_URL, timeout=120, headers={"User-Agent": "driftwatch-ml/0.1"})
        r.raise_for_status()
        zip_path.write_bytes(r.content)
    raw_dir.mkdir(exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(raw_dir)
    pp = gpd.read_file(raw_dir / "ne_10m_populated_places_simple.shp")
    t = pp[pp["adm0_a3"].isin(["LTU", "BLR"])][["name", "adm0_a3", "pop_max", "geometry"]]
    out = cfg.BORDERS_DIR / "towns_lt_by.geojson"
    t.to_crs("EPSG:4326").to_file(out, driver="GeoJSON")
    n_by, n_lt = int((t["adm0_a3"] == "BLR").sum()), int((t["adm0_a3"] == "LTU").sum())
    print(f"wrote {out}: {len(t)} towns ({n_by} BY, {n_lt} LT)")
    return len(t) > 0


if __name__ == "__main__":
    sys.exit(main())
