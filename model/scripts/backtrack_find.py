"""cli: launch areas for a found cargo (model.backtrack.backtrack_find) + plot.

usage: .venv/bin/python model/scripts/backtrack_find.py [--lon 25.28 --lat 54.63 --time 2025-10-04T21:00:00Z]
       [--no-time] [--n 800] [--seed 42] [--out data/out/backtrack.png]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from model import config as cfg  # noqa: E402


def plot(res: dict, find: dict, out: Path) -> None:
    import geopandas as gpd
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from shapely.geometry import shape

    fig, ax = plt.subplots(figsize=(9, 8))
    gpd.read_file(cfg.BORDERS_DIR / "lt_by.geojson").boundary.plot(ax=ax, color="k", lw=0.9, zorder=3)
    colors = {80: "#8fb8de", 50: "#2b6cb0"}
    for f in sorted(res["launch_contours"]["features"], key=lambda f: -f["properties"]["level"]):
        lv = f["properties"]["level"]
        gpd.GeoSeries([shape(f["geometry"])]).plot(ax=ax, color=colors[lv], alpha=0.85, edgecolor="#1a365d",
                                                   linewidth=0.4, zorder=2)
        ax.fill([], [], color=colors[lv], label=f"{lv}% launch zone ({f['properties']['area_km2']:.0f} km²)")
    for tr in res["tracks_sample"]:
        c = np.array(tr)
        ax.plot(c[:, 0], c[:, 1], color="#7b341e", lw=0.6, alpha=0.6, zorder=4)
    ax.plot([], [], color="#7b341e", lw=0.8, label=f"backward tracks ({len(res['tracks_sample'])})")
    pts = np.array([f["geometry"]["coordinates"] for f in res["launch_heatmap"]["features"]])
    if pts.size:
        ax.scatter(pts[:, 0], pts[:, 1], s=2, color="#1a365d", alpha=0.3, zorder=2.5, label="launch points (Belarus)")
    ax.plot(find["lon"], find["lat"], "X", ms=13, color="#c0392b", mec="w", zorder=6, label="find")
    if res["launch_centroid"]:
        c = res["launch_centroid"]
        ax.plot(c["lon"], c["lat"], "o", ms=9, color="#f59e0b", mec="k", zorder=6, label="densest launch area")
    xs = [find["lon"]] + ([] if not pts.size else [pts[:, 0].min(), pts[:, 0].max()])
    ys = [find["lat"]] + ([] if not pts.size else [pts[:, 1].min(), pts[:, 1].max()])
    ax.set_xlim(min(xs) - 0.3, max(xs) + 0.3)
    ax.set_ylim(min(ys) - 0.2, max(ys) + 0.2)
    ax.set_aspect(1 / np.cos(np.radians(np.mean(ys))))
    m = res["meta"]
    ax.set_title(f"backtrack from ({find['lon']}, {find['lat']}) {find.get('time') or 'night ' + str(m.get('night'))}\n"
                 f"n={m['n']}, in Belarus {m['n_in_belarus']}, lost {m['n_lost']}, elsewhere {m.get('n_elsewhere', 0)}")
    ax.set_xlabel("lon")
    ax.set_ylabel("lat")
    ax.legend(loc="lower right", fontsize=8)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=130, bbox_inches="tight")
    plt.close(fig)


def main() -> int:
    from model.backtrack import backtrack_find
    from model.wind import get_wind_field

    ap = argparse.ArgumentParser()
    ap.add_argument("--lon", type=float, default=25.28)
    ap.add_argument("--lat", type=float, default=54.63)
    ap.add_argument("--time", default="2025-10-04T21:00:00Z")
    ap.add_argument("--no-time", action="store_true", help="find without a time (sample the night)")
    ap.add_argument("--n", type=int, default=800)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--out", type=Path, default=cfg.DATA_DIR / "out" / "backtrack.png")
    a = ap.parse_args()

    find = {"lon": a.lon, "lat": a.lat, "time": None if a.no_time else a.time}
    get_wind_field()  # load era5 once, outside the timing
    t0 = time.perf_counter()
    res = backtrack_find(find, n=a.n, seed=a.seed)
    sec = time.perf_counter() - t0
    print(f"find {find}: {sec:.2f} s")
    print("meta:", json.dumps(res["meta"], default=str))
    print("launch_centroid:", res["launch_centroid"])
    print("contours:", [(f["properties"]["level"], f["properties"]["area_km2"]) for f in res["launch_contours"]["features"]],
          f"heatmap points {len(res['launch_heatmap']['features'])}, tracks {len(res['tracks_sample'])}")
    plot(res, find, a.out)
    print(f"plot: {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
