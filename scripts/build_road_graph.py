"""Download the OSM road graph for ROUTING_BACKEND=osm and pickle it (run once, offline).

    uv run python scripts/build_road_graph.py                      # demo bbox (config)
    uv run python scripts/build_road_graph.py --bbox aoi           # full AOI (slow on Overpass)
    uv run python scripts/build_road_graph.py --bbox 24.9,54.4,25.6,54.8 --out data/roads/x.pkl

Keeps forest/farm tracks (collectors drive them). If Overpass fails, retries without tracks
and warns. Steps:
1. download (osmnx HTTP cache in data/roads/osmnx_cache: re-runs do not re-download);
2. clip to Lithuania + 100 m (boundary from Nominatim, cached in data/boundaries/lt.geojson);
   edges leaving the buffered boundary are dropped;
3. largest weakly connected component; removed Lithuanian nodes -> out/removed_lt_nodes.geojson;
4. urban mask (OSM landuse=residential/commercial/industrial, place=city/town polygons):
   node attribute `urban` (within 50 m of one; residential polygons < 0.2 km2 ignored), used
   to keep checkpoints out of built-up areas. `--urban-only` recomputes just these flags on an existing pickle.
Output: pickle of {"graph": lat/lon MultiDiGraph, "meta": {...}}; the projected copy
(EPSG:3346) is computed on load by api/v1/services/osm_routing.py.
"""

from __future__ import annotations

import argparse
import pickle
import sys
import time
from pathlib import Path

import geopandas as gpd
import osmnx as ox
import shapely
from shapely.geometry import LineString

from core.config import ROOT, load_params

FILTER_WITH_TRACKS = (
    '["highway"~"motorway|motorway_link|trunk|trunk_link|primary|primary_link|secondary|'
    'secondary_link|tertiary|tertiary_link|unclassified|residential|living_street|service|track"]'
    '["access"!~"private|no"]["motor_vehicle"!~"no"]'
)
FILTER_NO_TRACKS = FILTER_WITH_TRACKS.replace("|track", "")
KEEP_EDGE = ("highway", "name", "ref", "length", "speed_kph", "travel_time", "geometry")
BOUNDARY = ROOT / "data" / "boundaries" / "lt.geojson"
CLIP_BUFFER_M = 100
URBAN_BUFFER_M = 50
URBAN_MIN_RESIDENTIAL_KM2 = 0.2  # smaller residential polygons = hamlets/homesteads: rural
URBAN_TAGS = {"landuse": ["residential", "commercial", "industrial"], "place": ["city", "town"]}


def lt_boundary():
    """Lithuania polygon (lon/lat), downloaded once from Nominatim and cached."""
    if not BOUNDARY.exists():
        BOUNDARY.parent.mkdir(parents=True, exist_ok=True)
        ox.geocode_to_gdf("Lithuania")[["geometry", "display_name", "osm_id"]].to_file(
            BOUNDARY, driver="GeoJSON"
        )
    return gpd.read_file(BOUNDARY).geometry.union_all()


def _metric(geom):
    return gpd.GeoSeries([geom], crs=4326).to_crs(3346).iloc[0]


def clip_to(G, area_ll, buffer_m: float):
    """Keep nodes inside area + buffer, drop edges whose geometry leaves it."""
    zone = gpd.GeoSeries([_metric(area_ll).buffer(buffer_m)], crs=3346).to_crs(4326).iloc[0]
    shapely.prepare(zone)
    nodes = list(G.nodes)
    xs = [G.nodes[n]["x"] for n in nodes]
    ys = [G.nodes[n]["y"] for n in nodes]
    keep = {n for n, ok in zip(nodes, shapely.contains_xy(zone, xs, ys)) if ok}
    H = G.subgraph(keep).copy()
    leaving = []
    for u, v, k, d in H.edges(keys=True, data=True):
        geom = d.get("geometry") or LineString(
            [(H.nodes[u]["x"], H.nodes[u]["y"]), (H.nodes[v]["x"], H.nodes[v]["y"])]
        )
        if not zone.contains(geom):
            leaving.append((u, v, k))
    H.remove_edges_from(leaving)
    H.remove_nodes_from([n for n in list(H.nodes) if H.degree(n) == 0])
    return H, len(leaving)


def flag_urban(G, bbox) -> tuple[int, int]:
    """Set node attr `urban`: within URBAN_BUFFER_M of an OSM built-up polygon.

    Built-up = landuse commercial/industrial, residential >= URBAN_MIN_RESIDENTIAL_KM2, or
    place=city/town polygons. The buffer matters: landuse polygons cover blocks, not the
    streets between them, so city arterials would otherwise count as rural. Small residential
    polygons (hamlets) are skipped, else ~80 % of rural nodes become "urban".
    Uses an STRtree (no polygon union). Returns (polygons used, urban nodes).
    """
    f = ox.features_from_bbox(bbox, tags=URBAN_TAGS)
    f = f[f.geom_type.isin(["Polygon", "MultiPolygon"])].to_crs(3346)
    landuse = f["landuse"] if "landuse" in f else gpd.pd.Series(None, index=f.index)
    small = (landuse == "residential") & (f.area < URBAN_MIN_RESIDENTIAL_KM2 * 1e6)
    f = f[~small]
    polys = shapely.buffer(f.geometry.values, URBAN_BUFFER_M, quad_segs=2)
    tree = shapely.STRtree(polys)
    ids = list(G.nodes)
    pts = gpd.GeoSeries(
        gpd.points_from_xy([G.nodes[n]["x"] for n in ids], [G.nodes[n]["y"] for n in ids]),
        crs=4326,
    ).to_crs(3346)
    hit_pts, _ = tree.query(pts.values, predicate="intersects")
    urban = set(hit_pts.tolist())
    for k, n in enumerate(ids):
        G.nodes[n]["urban"] = k in urban
    return len(f), len(urban)


def reflag_urban(path: Path, bbox) -> None:
    """Recompute `urban` on an existing graph pickle (Overpass data from the cache)."""
    t0 = time.time()
    with path.open("rb") as fh:
        obj = pickle.load(fh)
    n_poly, n_urban = flag_urban(obj["graph"], bbox)
    obj["meta"].update(
        urban_polygons=n_poly, urban_buffer_m=URBAN_BUFFER_M,
        urban_min_residential_km2=URBAN_MIN_RESIDENTIAL_KM2,
    )  # fmt: skip
    with path.open("wb") as fh:
        pickle.dump(obj, fh, protocol=pickle.HIGHEST_PROTOCOL)
    n = len(obj["graph"])
    print(f"urban: {n_poly} polygons (+{URBAN_BUFFER_M} m), {n_urban} of {n} nodes urban "
          f"({n_urban / n:.1%}); rewrote {path} in {time.time() - t0:.0f} s")  # fmt: skip


def removed_report(G_before, G_after, out: Path) -> None:
    gone = [n for n in G_before.nodes if n not in G_after]
    if not gone:
        print("component step removed no Lithuanian nodes")
        return
    gdf = gpd.GeoDataFrame(
        {"osmid": gone},
        geometry=gpd.points_from_xy([G_before.nodes[n]["x"] for n in gone],
                                    [G_before.nodes[n]["y"] for n in gone]),
        crs=4326,
    )  # fmt: skip
    out.parent.mkdir(parents=True, exist_ok=True)
    gdf.to_file(out, driver="GeoJSON")
    print(f"removed LT nodes: bbox {[round(v, 3) for v in gdf.total_bounds]} -> {out}")


def parse_bbox(s: str) -> tuple[float, float, float, float]:
    p = load_params()
    if s == "demo":
        return tuple(p["routing"]["demo_bbox"])
    if s == "aoi":
        a = p["aoi"]
        return (a["lon_min"], a["lat_min"], a["lon_max"], a["lat_max"])
    left, bottom, right, top = (float(v) for v in s.split(","))
    if not (left < right and bottom < top):
        raise argparse.ArgumentTypeError("bbox must be left,bottom,right,top")
    return (left, bottom, right, top)


def hwy_speeds() -> dict[str, float]:
    sp = dict(load_params()["routing"]["speeds_kmh"])
    for base in ("motorway", "trunk", "primary", "secondary", "tertiary"):
        sp.setdefault(f"{base}_link", sp[base])
    return sp


def download(bbox, custom_filter):
    return ox.graph_from_bbox(bbox, custom_filter=custom_filter, simplify=True, retain_all=True)


def build(bbox, out: Path, tracks: bool = True) -> None:
    t0 = time.time()
    print(f"bbox (left, bottom, right, top) = {bbox}")
    used_tracks = tracks
    try:
        G = download(bbox, FILTER_WITH_TRACKS if tracks else FILTER_NO_TRACKS)
    except Exception as e:  # Overpass timeout / 429 / 504 ...
        if not tracks:
            raise
        print(f"WARNING: Overpass failed with tracks ({type(e).__name__}: {e}).", file=sys.stderr)
        print("WARNING: retrying WITHOUT highway=track; forest/farm tracks will be missing,",
              "so checkpoints and ETAs ignore them.", file=sys.stderr)  # fmt: skip
        used_tracks = False
        G = download(bbox, FILTER_NO_TRACKS)
    print(f"downloaded {len(G)} nodes, {G.number_of_edges()} edges in {time.time() - t0:.0f} s")

    n0 = len(G)
    t1 = time.time()
    lt = lt_boundary()
    G_lt, n_cross = clip_to(G, lt, CLIP_BUFFER_M)
    n1 = len(G_lt)
    G = ox.truncate.largest_component(G_lt, strongly=False)
    n2 = len(G)
    print(f"clip to LT (+{CLIP_BUFFER_M} m): removed {n0 - n1} nodes, {n_cross} border-crossing "
          f"edges; component step removed {n1 - n2} more LT nodes ({time.time() - t1:.0f} s)")  # fmt: skip
    removed_report(G_lt, G, ROOT / "out" / "removed_lt_nodes.geojson")

    t1 = time.time()
    n_poly, n_urban = flag_urban(G, bbox)
    print(f"urban: {n_poly} polygons (+{URBAN_BUFFER_M} m), {n_urban} of {len(G)} nodes urban "
          f"({time.time() - t1:.0f} s)")  # fmt: skip

    G = ox.routing.add_edge_speeds(
        G, hwy_speeds=hwy_speeds(), fallback=load_params()["routing"]["fallback_kmh"]
    )
    G = ox.routing.add_edge_travel_times(G)
    for _, data in G.nodes(data=True):
        for k in [k for k in data if k not in ("x", "y", "urban")]:
            del data[k]
    for _, _, data in G.edges(data=True):
        for k in [k for k in data if k not in KEEP_EDGE]:
            del data[k]

    out.parent.mkdir(parents=True, exist_ok=True)
    meta = {"bbox": bbox, "tracks": used_tracks, "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "osmnx": ox.__version__, "clipped_to": "LT", "clip_buffer_m": CLIP_BUFFER_M,
            "nodes_downloaded": n0, "nodes_after_clip": n1, "urban_polygons": n_poly,
            "urban_buffer_m": URBAN_BUFFER_M}  # fmt: skip
    with out.open("wb") as f:
        pickle.dump({"graph": G, "meta": meta}, f, protocol=pickle.HIGHEST_PROTOCOL)
    size = out.stat().st_size / 1e6
    print(f"largest component: {len(G)} nodes, {G.number_of_edges()} edges")
    print(f"tracks included: {used_tracks}")
    print(f"wrote {out} ({size:.0f} MB) in {time.time() - t0:.0f} s total")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--bbox", type=parse_bbox, default="demo",
                    help="'demo' (default), 'aoi', or left,bottom,right,top in lon/lat")  # fmt: skip
    ap.add_argument("--out", type=Path, default=None, help="default: routing.graph_path")
    ap.add_argument("--no-tracks", action="store_true", help="exclude highway=track")
    ap.add_argument("--timeout", type=int, default=300, help="Overpass timeout, seconds")
    ap.add_argument("--urban-only", action="store_true",
                    help="only recompute node `urban` flags in the existing --out pickle")  # fmt: skip
    a = ap.parse_args(argv)
    bbox = a.bbox if isinstance(a.bbox, tuple) else parse_bbox(a.bbox)
    out = a.out or ROOT / load_params()["routing"]["graph_path"]
    ox.settings.requests_timeout = a.timeout
    ox.settings.use_cache = True  # re-runs skip finished Overpass sub-queries
    ox.settings.cache_folder = str(ROOT / "data" / "roads" / "osmnx_cache")  # git-ignored
    if a.urban_only:
        reflag_urban(out, bbox)
        return
    build(bbox, out, tracks=not a.no_tracks)


if __name__ == "__main__":
    main()
