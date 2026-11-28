"""back-trajectory validation + closing pitch slide.

model level (+ plot):  .venv/bin/python model/scripts/check_backtrack.py
backend end-to-end:    uv run python model/scripts/check_backtrack.py --api
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from model import config as cfg  # noqa: E402

NIGHT = "2025-10-04"
TRUTH_SEED = 9999  # independent forward ensemble (same as filter validation)
N_TRUTHS = 20
FIND_NOISE_M = 300.0
FIND_DELAY_MAX_S = 3 * 3600
VALIDATION_JSON = cfg.DATA_DIR / "out" / "radar_track_validation_20251004.json"  # demo truth (check_radar_track.py)


def _truth_ensemble():
    from model.simulate import PARTIAL_WINDOW_LOCAL, needs_partial_window, simulate_raw

    window = PARTIAL_WINDOW_LOCAL if needs_partial_window(NIGHT) else None
    return simulate_raw(NIGHT, n=400, seed=TRUTH_SEED, launch_window_local=window), window


def _find_from_truth(lon, lat, t_land, rng):
    fy = lat + rng.normal(0, FIND_NOISE_M) / 111320.0
    fx = lon + rng.normal(0, FIND_NOISE_M) / (111320.0 * np.cos(np.radians(lat)))
    return float(fx), float(fy), float(t_land + rng.uniform(0, FIND_DELAY_MAX_S))


def _inside(cm, lon, lat) -> tuple[bool, float]:
    import shapely

    from model.postprocess import to_metric

    x, y = to_metric([lon], [lat])
    p = shapely.points(x[0], y[0])
    z = cm[0.8]
    return bool(z.contains(p)), 0.0 if z.contains(p) else float(z.distance(p)) / 1000


def plot_demo(bt, truth_launch, out: Path, partial: bool, dpi: int = 130) -> None:
    import geopandas as gpd
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(10, 8.5))
    gpd.read_file(cfg.BORDERS_DIR / "lt_by.geojson").boundary.plot(ax=ax, color="k", lw=1.0, zorder=3)
    colors = {0.95: "#dbe9f6", 0.8: "#8fb8de", 0.5: "#2b6cb0"}
    cl = bt.contours_lonlat()
    for lv in (0.95, 0.8, 0.5):
        gpd.GeoSeries([cl[lv]]).plot(ax=ax, color=colors[lv], alpha=0.9, edgecolor="#1a365d",
                                      linewidth=0.4, zorder=2)
    for tr in bt.tracks_sample:
        c = np.array(tr["coordinates"])
        ax.plot(c[:, 0], c[:, 1], color="#7b341e", lw=0.6, alpha=0.55, zorder=4)
    flon, flat, _ = bt.find
    ax.plot(flon, flat, marker="X", color="#c0392b", markersize=15, markeredgecolor="w", zorder=7)
    p = bt.params
    clon, clat = p["launch_centroid"]
    ax.plot(clon, clat, marker="o", color="#1a365d", markersize=9, markeredgecolor="w", zorder=7)
    if truth_launch is not None:
        ax.plot(*truth_launch, marker="x", color="k", markersize=11, mew=2.5, zorder=8)
    alon, alat = cfg.VILNIUS_AIRPORT
    ax.plot(alon, alat, marker="*", color="orange", markersize=15, markeredgecolor="k", zorder=6)
    xs = [flon, alon] + [g for g in (cl[0.95].bounds[0], cl[0.95].bounds[2])]
    ys = [flat, alat] + [g for g in (cl[0.95].bounds[1], cl[0.95].bounds[3])]
    x0, x1, y0, y1 = min(xs) - 0.25, max(xs) + 0.25, min(ys) - 0.2, max(ys) + 0.2
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    # country labels inside each country's visible part (not in poland/latvia)
    from shapely.geometry import box

    from model.simulate import _countries

    view = box(x0, y0, x1, y1)
    busy = cl[0.95].buffer(0.05)  # keep labels off the zones / centroid
    for iso, name in (("BLR", "BELARUS"), ("LTU", "LITHUANIA")):
        vis = _countries()[iso].intersection(view)
        free = vis.difference(busy)
        vis = free if not free.is_empty else vis
        if not vis.is_empty:
            pt = vis.representative_point()
            ax.text(pt.x, pt.y, name, fontsize=13, color="#555", weight="bold", ha="center",
                    alpha=0.8, zorder=5)
    ax.set_aspect(1 / np.cos(np.radians(np.mean(ys))))
    ax.set_xlabel("lon")
    ax.set_ylabel("lat")
    town = p.get("nearest_by_town")
    sub = (f"80% launch zone {p['area80_km2']:,.0f} km², centroid {p['centroid_to_border_km']:.0f} km "
           f"inside Belarus" + (f", ~{town['distance_km']:.0f} km from {town['name']}" if town else ""))
    ax.set_title("Where was it launched? Back-trajectories from the found cargo\n" + sub
                 + ("\nPARTIAL: 10-04 wind only" if partial else ""), fontsize=12,
                 color="firebrick" if partial else "k")
    handles = [plt.Rectangle((0, 0), 1, 1, color=colors[lv]) for lv in (0.5, 0.8, 0.95)]
    handles += [plt.Line2D([], [], color="#7b341e", lw=1),
                plt.Line2D([], [], marker="X", ls="", color="#c0392b", markeredgecolor="w", markersize=11),
                plt.Line2D([], [], marker="o", ls="", color="#1a365d", markersize=8),
                plt.Line2D([], [], marker="x", ls="", color="k", markersize=9, mew=2),
                plt.Line2D([], [], marker="*", ls="", color="orange", markeredgecolor="k", markersize=11)]
    labels = ["50% launch zone", "80% launch zone", "95% launch zone", "back-trajectories (40)",
              "find point", "launch centroid", "true launch (hidden from model)", "Vilnius airport"]
    ax.legend(handles, labels, loc="lower right", fontsize=8, framealpha=0.9)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=dpi, bbox_inches="tight")


def main_model() -> int:
    from model.backtrack import backtrack
    from model.simulate import LANDED_LT
    from model.wind import from_epoch, to_epoch

    truth_sim, window = _truth_ensemble()
    partial = window is not None
    if partial:
        print("*** PARTIAL: 10-04 wind only (truths launched 17:00-22:00 local) ***")
    n = cfg.N_DEFAULT
    rng = np.random.default_rng(2024)
    cand = rng.permutation(np.flatnonzero(truth_sim.status == LANDED_LT))[:N_TRUTHS]
    rows = []
    print(f"== {len(cand)} truths from independent forward run seed {TRUTH_SEED}, n_back={n} ==")
    for j, i in enumerate(cand):
        fx, fy, ft = _find_from_truth(truth_sim.end_lon[i], truth_sim.end_lat[i], truth_sim.end_time[i], rng)
        bt = backtrack(fx, fy, ft, n=n, seed=500 + j)
        tl = (float(truth_sim.launch_lon[i]), float(truth_sim.launch_lat[i]))
        hit, dist = _inside(bt.contours_m, *tl) if bt.launch_lon.size else (False, np.nan)
        cdist = float(np.hypot((bt.params["launch_centroid"][0] - tl[0]) * 111.32 * np.cos(np.radians(tl[1])),
                               (bt.params["launch_centroid"][1] - tl[1]) * 111.32)) if bt.launch_lon.size else np.nan
        rows.append(dict(truth_index=int(i), find=[round(fx, 5), round(fy, 5)], find_time=from_epoch(ft),
                         find_delay_min=round((ft - truth_sim.end_time[i]) / 60, 1),
                         true_launch=[round(tl[0], 5), round(tl[1], 5)], hit80=hit, dist_to_zone80_km=round(dist, 2),
                         centroid_error_km=round(cdist, 1), area80_km2=bt.params.get("area80_km2"),
                         share_in_belarus_all=bt.params["share_in_belarus_all"], runtime_s=round(bt.runtime_s, 2)))
        r = rows[-1]
        print(f"  truth {i:>3}: find +{r['find_delay_min']:5.0f} min  area80 {r['area80_km2']:7.0f} km²  "
              f"true launch {'INSIDE' if hit else f'{dist:5.1f} km out'}  centroid err {cdist:5.1f} km  "
              f"BY share {r['share_in_belarus_all']:.2f}  {bt.runtime_s:.2f} s")
    summary = {
        "n_truths": len(rows), "n_back": n, "partial": partial,
        "hit_rate_80": round(float(np.mean([r["hit80"] for r in rows])), 3),
        "median_area80_km2": round(float(np.median([r["area80_km2"] for r in rows])), 1),
        "median_centroid_error_km": round(float(np.median([r["centroid_error_km"] for r in rows])), 1),
        "median_miss_km": round(float(np.median([r["dist_to_zone80_km"] for r in rows if not r["hit80"]] or [0])), 1),
        "median_share_in_belarus_all": round(float(np.median([r["share_in_belarus_all"] for r in rows])), 3),
        "runtime_s_median": round(float(np.median([r["runtime_s"] for r in rows])), 2),
        "runtime_s_max": round(float(max(r["runtime_s"] for r in rows)), 2),
    }
    print("\nsummary:")
    for k, v in summary.items():
        print(f"  {k}: {v}")

    # demo: the radar-track demo truth
    v = json.loads(VALIDATION_JSON.read_text())
    typ = v["demo"]
    lon, lat = typ["truth_landing"]
    t_land = to_epoch(typ["truth_landing_time"])
    bt = backtrack(lon, lat, t_land + 3600, n=n, seed=cfg.SEED_BACKTRACK)  # found 1 h after landing
    # the typical case's truth comes from the same independent ensemble: look up its true launch
    d = np.hypot(truth_sim.end_lon - lon, truth_sim.end_lat - lat)
    i = int(np.argmin(d))
    truth_launch = (float(truth_sim.launch_lon[i]), float(truth_sim.launch_lat[i])) if d[i] < 1e-4 else None  # json rounds to 5 dp
    hit, dist = _inside(bt.contours_m, *truth_launch) if truth_launch else (None, None)
    p = bt.params
    print(f"\n== demo: find at typical filter truth landing ({lon}, {lat}), found 1 h after landing ==")
    print(f"runtime {bt.runtime_s:.2f} s; launch centroid {p['launch_centroid']}, area80 {p['area80_km2']} km² "
          f"(50%: {p['area_km2']['0.5']}, 95%: {p['area_km2']['0.95']}), centroid {p['centroid_to_border_km']} km "
          f"from border, nearest town {p['nearest_by_town']}, BY share {p['share_in_belarus_all']}, "
          f"median flight {p['flight_h_median']} h")
    if truth_launch:
        print(f"true launch {truth_launch}: {'INSIDE 80% zone' if hit else f'{dist:.1f} km outside 80% zone'}")
    png = cfg.PLOTS_DIR / "backtrack_demo_20251004.png"
    plot_demo(bt, truth_launch, png, partial)
    print(f"plot: {png}")

    out = cfg.DATA_DIR / "out" / "backtrack_validation_20251004.json"
    out.write_text(json.dumps({"night": NIGHT, "method": "truths from an independent forward ensemble; find = "
                               "truth landing + 300 m noise, found 0-3 h after landing; hit = true launch "
                               "inside the 80% launch zone", "summary": summary, "cases": rows,
                               "demo": {"find": [lon, lat], "find_time": from_epoch(t_land + 3600),
                                        "params": p, "true_launch": truth_launch,
                                        "true_launch_inside_80": hit}}, indent=1, default=str))
    print(f"wrote {out}")
    return 0


def main_api() -> int:
    os.environ["MODEL_BACKEND"] = "real"
    from fastapi.testclient import TestClient
    from shapely.geometry import shape

    from api.main import app
    from api.v1 import schemas as s
    from model.wind import from_epoch, to_epoch

    typ = json.loads(VALIDATION_JSON.read_text())["demo"]
    lon, lat = typ["truth_landing"]
    find = {"lat": lat, "lon": lon, "time": from_epoch(to_epoch(typ["truth_landing_time"]) + 3600)}
    client = TestClient(app)
    for label in ("cold", "warm"):
        t0 = time.perf_counter()
        r = client.post("/api/v1/backtrack", json={"find": find})
        sec = time.perf_counter() - t0
        assert r.status_code == 200, r.text
    body = r.json()
    s.BacktrackResponse.model_validate(body)
    feats = sorted(body["launch_contours"]["features"], key=lambda f: f["properties"]["level"])
    areas = [f["properties"]["area_km2"] for f in feats]
    print(f"/backtrack (MODEL_BACKEND=real): last call {sec:.2f} s ({label}), {len(r.content) / 1e6:.2f} MB, "
          f"source={body['meta']['source']}")
    print(f"  launch_contours areas {areas}, nested={areas[0] < areas[1] < areas[2]}, "
          f"valid={all(shape(f['geometry']).is_valid for f in feats)}")
    print(f"  launch_points {len(body['launch_points']['features'])}, share_in_belarus {body['share_in_belarus']}")
    print(f"  top_hotspots {[(h['rank'], h['lon'], h['lat'], h['share']) for h in body['top_hotspots']]}")
    return 0


if __name__ == "__main__":
    sys.exit(main_api() if "--api" in sys.argv else main_model())
