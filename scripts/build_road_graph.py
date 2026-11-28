"""Download the OSM road graph for ROUTING_BACKEND=osm and pickle it (run once, offline).

    uv run python scripts/build_road_graph.py                      # demo bbox (config)
    uv run python scripts/build_road_graph.py --bbox aoi           # full AOI (slow on Overpass)
    uv run python scripts/build_road_graph.py --bbox 24.9,54.4,25.6,54.8 --out data/roads/x.pkl

Keeps forest/farm tracks (collectors drive them). If Overpass fails, retries without tracks
and warns. Output: pickle of {"graph": lat/lon MultiDiGraph, "meta": {...}}; the projected
copy (EPSG:3346) is computed on load by api/v1/services/osm_routing.py.
"""

from __future__ import annotations

import argparse
import pickle
import sys
import time
from pathlib import Path

import osmnx as ox

from core.config import ROOT, load_params

FILTER_WITH_TRACKS = (
    '["highway"~"motorway|motorway_link|trunk|trunk_link|primary|primary_link|secondary|'
    'secondary_link|tertiary|tertiary_link|unclassified|residential|living_street|service|track"]'
    '["access"!~"private|no"]["motor_vehicle"!~"no"]'
)
FILTER_NO_TRACKS = FILTER_WITH_TRACKS.replace("|track", "")
KEEP_EDGE = ("highway", "name", "ref", "length", "speed_kph", "travel_time", "geometry")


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

    G = ox.truncate.largest_component(G, strongly=False)
    G = ox.routing.add_edge_speeds(
        G, hwy_speeds=hwy_speeds(), fallback=load_params()["routing"]["fallback_kmh"]
    )
    G = ox.routing.add_edge_travel_times(G)
    for _, data in G.nodes(data=True):
        for k in [k for k in data if k not in ("x", "y")]:
            del data[k]
    for _, _, data in G.edges(data=True):
        for k in [k for k in data if k not in KEEP_EDGE]:
            del data[k]

    out.parent.mkdir(parents=True, exist_ok=True)
    meta = {"bbox": bbox, "tracks": used_tracks, "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "osmnx": ox.__version__}  # fmt: skip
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
    a = ap.parse_args(argv)
    bbox = a.bbox if isinstance(a.bbox, tuple) else parse_bbox(a.bbox)
    out = a.out or ROOT / load_params()["routing"]["graph_path"]
    ox.settings.requests_timeout = a.timeout
    ox.settings.use_cache = True  # re-runs skip finished Overpass sub-queries
    ox.settings.cache_folder = str(ROOT / "data" / "roads" / "osmnx_cache")  # git-ignored
    build(bbox, out, tracks=not a.no_tracks)


if __name__ == "__main__":
    main()
