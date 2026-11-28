"""end-to-end check of the real model through the api (MODEL_BACKEND=real, TestClient).

1) project env (fastapi):   uv run python model/scripts/check_post.py
2) model env (matplotlib):  .venv/bin/python model/scripts/check_post.py --plot
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

os.environ["MODEL_BACKEND"] = "real"
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np  # noqa: E402
from shapely.geometry import shape  # noqa: E402

from model import config as cfg  # noqa: E402

NIGHT = "2025-10-04"
OUT_DIR = cfg.DATA_DIR / "out"


def post(client, body):
    t0 = time.perf_counter()
    r = client.post("/api/v1/simulate", json=body)
    dt = time.perf_counter() - t0
    assert r.status_code == 200, r.text
    return r, dt


def check_geoms(body) -> list[str]:
    errs = []
    for layer in ("contours", "heatmap", "particles"):
        for f in body[layer]["features"]:
            g = shape(f["geometry"])
            if not g.is_valid or g.is_empty:
                errs.append(f"{layer} feature {f['id']} invalid/empty")
    feats = sorted(body["contours"]["features"], key=lambda f: f["properties"]["level"])
    levels = [f["properties"]["level"] for f in feats]
    areas = [f["properties"]["area_km2"] for f in feats]
    if levels != [0.5, 0.8, 0.95]:
        errs.append(f"levels {levels}")
    if not areas[0] < areas[1] < areas[2]:
        errs.append(f"areas not increasing {areas}")
    gs = [shape(f["geometry"]) for f in feats]
    for (a, ga), (b, gb) in zip(zip(levels, gs), zip(levels[1:], gs[1:])):
        out = ga.difference(gb).area / max(ga.area, 1e-12)
        if out > 1e-6:
            errs.append(f"{a} not inside {b} ({100 * out:.3f}% outside)")
    return errs


def plot(body, tracks_sample, out: Path, partial: bool, dpi: int = 130) -> None:
    import geopandas as gpd
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(10, 8))
    gpd.read_file(cfg.BORDERS_DIR / "lt_by.geojson").boundary.plot(ax=ax, color="k", lw=0.9)
    colors = {0.95: "#fde0c5", 0.8: "#f4a261", 0.5: "#c0392b"}
    feats = sorted(body["contours"]["features"], key=lambda f: -f["properties"]["level"])
    for f in feats:
        lv, a = f["properties"]["level"], f["properties"]["area_km2"]
        gpd.GeoSeries([shape(f["geometry"])]).plot(ax=ax, color=colors[lv], alpha=0.8, edgecolor="k",
                                                   linewidth=0.4, zorder=2)
        ax.fill([], [], color=colors[lv], label=f"{int(lv * 100)}% zone: {a:.0f} km²")
    for tr in tracks_sample[:30]:
        c = np.array(tr["coordinates"])
        ax.plot(c[:, 0], c[:, 1], color="#1f3b73", lw=0.6, alpha=0.7, zorder=3)
    ax.plot([], [], color="#1f3b73", lw=0.8, label="sample tracks (30)")
    alon, alat = cfg.VILNIUS_AIRPORT
    ang = np.linspace(0, 2 * np.pi, 200)
    rad = cfg.AIRPORT_BUFFER_KM * 1000 / 111320
    ax.plot(alon + rad * np.cos(ang) / np.cos(np.radians(alat)), alat + rad * np.sin(ang),
            color="orange", lw=1.5, zorder=4)
    ax.plot(alon, alat, marker="*", color="orange", markersize=16, markeredgecolor="k", zorder=5)
    ax.plot([], [], marker="*", ls="", color="orange", markeredgecolor="k", markersize=9,
            label="Vilnius airport + 10 km")
    ax.set_xlim(cfg.LON_MIN, cfg.LON_MAX)
    ax.set_ylim(cfg.LAT_MIN, cfg.LAT_MAX)
    ax.set_aspect(1 / np.cos(np.radians((cfg.LAT_MIN + cfg.LAT_MAX) / 2)))
    risk = body["stats"]["airport_risk"]["probability"]
    ax.set_title(f"{body['night']} landing zones (MODEL_BACKEND=real), n={body['n_particles']}, "
                 f"airport risk {100 * risk:.1f}%" + ("\nPARTIAL: 10-04 only, launch window truncated"
                                                     if partial else ""),
                 color="firebrick" if partial else "k")
    ax.legend(loc="lower right", fontsize=8)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=dpi, bbox_inches="tight")


def plot_from_files() -> int:
    body = json.loads((OUT_DIR / "simulate_20251004.json").read_text())
    tracks = json.loads((OUT_DIR / "tracks_sample_20251004.json").read_text())
    partial = json.loads((OUT_DIR / "simulate_20251004.params.json").read_text())["partial"]
    png = cfg.PLOTS_DIR / "zones_20251004.png"
    plot(body, tracks, png, partial)
    print(f"plot: {png}")
    return 0


def main() -> int:
    if "--plot" in sys.argv:
        return plot_from_files()
    from fastapi.testclient import TestClient

    from api.main import app
    from api.v1 import schemas as s
    from api.v1.store import store

    client = TestClient(app)
    body_req = {"night": NIGHT, "n_particles": 2000, "seed": 42}
    r, cold = post(client, body_req)
    store.clear()  # force the api pipeline again; model run comes from the model cache
    r2, warm = post(client, body_req)
    body = r.json()
    s.SimulationResponse.model_validate(body)
    res = store.get(r2.json()["simulation_id"]).result
    p = res.params

    print(f"/simulate {NIGHT} MODEL_BACKEND=real n=2000 seed=42")
    if p["partial"]:
        print("*** PARTIAL: 10-04 only, launch window truncated "
              f"(launch {p['launch_window_local'][0]}-{p['launch_window_local'][1]} local) ***")
    print(f"runtime: cold {cold:.2f} s (wind load + simulation + products), "
          f"warm {warm:.2f} s (model cache hit) -> target < 3 s: "
          f"{'PASS' if cold < 3 else 'cold FAIL'} / {'PASS' if warm < 3 else 'FAIL'}")
    raw = len(r.content)
    print(f"response size: {raw / 1e6:.2f} MB raw ({len(r.json()['particles']['features'])} particles, "
          f"{len(body['heatmap']['features'])} heatmap pts)")

    errs = check_geoms(body)
    print("geometry/nesting:", "PASS" if not errs else "FAIL " + "; ".join(errs))
    feats = sorted(body["contours"]["features"], key=lambda f: f["properties"]["level"])
    print("contours area_km2:", {f["properties"]["level"]: f["properties"]["area_km2"] for f in feats})
    st = body["stats"]
    print(f"stats: zone80 {st['zone80_area_km2']} km², airport_risk {st['airport_risk']}, "
          f"shares (LT-conditioned, coarse api outlines) lt={st['share_in_lithuania']} "
          f"by={st['share_back_to_belarus']} other={st['share_outside_lithuania']}")
    keys = ["viability", "share_in_lithuania_launched", "share_back_to_belarus",
            "share_outside_lithuania", "partial", "launch_window_local", "launch_centroid",
            "t_float_median_s", "t_float_sigma", "n_launched", "n_lt", "shortfall", "wind_range"]
    print("params (model extras):")
    for k in keys:
        print(f"  {k}: {p[k]}")
    st8 = res.model_state
    sim = st8.sim()
    print(f"model_state: key={st8.key}, full tracks {sim.tracks.shape} "
          f"({sim.tracks.nbytes / 1e6:.0f} MB, model cache), tracks_sample {len(st8.tracks_sample)} x "
          f"~{int(np.median([len(t['coordinates']) for t in st8.tracks_sample]))} pts "
          f"({len(json.dumps(st8.tracks_sample)) / 1e3:.0f} KB as json)")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "simulate_20251004.json").write_text(json.dumps(body))
    (OUT_DIR / "tracks_sample_20251004.json").write_text(json.dumps(st8.tracks_sample))
    (OUT_DIR / "simulate_20251004.params.json").write_text(json.dumps({k: p[k] for k in keys}))
    print(f"wrote {OUT_DIR}/simulate_20251004.json (+ .params.json, tracks_sample_20251004.json)")
    print("plot: run with --plot in the model env (.venv)")
    return 0 if not errs else 1


if __name__ == "__main__":
    sys.exit(main())
