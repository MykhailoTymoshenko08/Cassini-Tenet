"""particle-filter validation with synthetic radar.

model level (+ plot):  .venv/bin/python model/scripts/check_filter.py [--n N] [--summary-json PATH]
backend end-to-end:    uv run python model/scripts/check_filter.py --api
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from model import config as cfg  # noqa: E402

NIGHT = "2025-10-04"
PRIOR_SEED = cfg.SEED_SIMULATE  # params.yaml balloon.default_seeds (= api default)
DEMO_SEED = 7
TRUTH_SEED = 9999  # independent ensemble for hidden truths
N_TRUTHS = 20


def zone_hit(contours_m: dict, lon: float, lat: float) -> tuple[bool, float]:
    """truth inside the 80% zone? and distance to it (km, 0 if inside)."""
    import shapely

    from model.postprocess import to_metric

    x, y = to_metric([lon], [lat])
    pt = shapely.points(x[0], y[0])
    z = contours_m[0.8]
    inside = bool(z.contains(pt))
    return inside, 0.0 if inside else float(z.distance(pt)) / 1000.0


def run_case(state0, prior_sim, truth_sim, seed: int, verbose: bool = False) -> dict:
    from model import postprocess as pp
    from model import service
    from model.synthetic_radar import make_synthetic_radar

    marks, truth = make_synthetic_radar(prior_sim, k=2, seed=seed, truth_sim=truth_sim)
    out = {"truth": truth, "marks": marks, "steps": []}
    st = state0
    cm = pp.contours_metric(prior_sim)
    hit, dist = zone_hit(cm, truth["landing_lon"], truth["landing_lat"])
    out["steps"].append(dict(area80=pp.area_km2(cm[0.8]), hit=hit, dist_km=dist, contours=cm,
                             sim=prior_sim, ess=None, sigma=None, warning=None, sec=0.0))
    for m in marks:
        t0 = time.perf_counter()
        post, _, extra, st = service.assimilate(st, m)
        sec = time.perf_counter() - t0
        cm = pp.contours_metric(post)
        hit, dist = zone_hit(cm, truth["landing_lon"], truth["landing_lat"])
        out["steps"].append(dict(area80=extra["area80_posterior"], hit=hit, dist_km=dist, contours=cm,
                                 sim=post, ess=extra["ess"], sigma=extra["sigma_used_km"],
                                 warning=extra["warning"], sec=sec))
    return out


def plot_demo(case: dict, partial: bool, out: Path, dpi: int = 130) -> None:
    import geopandas as gpd
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from model.postprocess import geom_to_lonlat

    borders = gpd.read_file(cfg.BORDERS_DIR / "lt_by.geojson")
    default = ["prior (no radar)", "after radar mark 1", "after radar mark 2"]
    titles = [default[j] if "label" not in s else "prior (no radar)" if s["label"] == "prior" else f"after {s['label']}"
              for j, s in enumerate(case["steps"])]
    colors = {0.95: "#fde0c5", 0.8: "#f4a261", 0.5: "#c0392b"}
    steps = case["steps"]
    fig, axes = plt.subplots(1, len(steps), figsize=(5.4 * len(steps), 6.6))
    tl = case["truth"]
    # zoom: union of the prior zone95 and all marks
    b = geom_to_lonlat(steps[0]["contours"][0.95]).bounds
    xs = [b[0], b[2], tl["landing_lon"]] + [m.lon for m in case["marks"]]
    ys = [b[1], b[3], tl["landing_lat"]] + [m.lat for m in case["marks"]]
    pad = 0.15
    for j, (ax, s) in enumerate(zip(np.atleast_1d(axes), steps)):
        borders.boundary.plot(ax=ax, color="k", lw=0.9)
        for lv in (0.95, 0.8, 0.5):
            gpd.GeoSeries([geom_to_lonlat(s["contours"][lv])]).plot(
                ax=ax, color=colors[lv], alpha=0.85, edgecolor="k", linewidth=0.3)
        for i, m in enumerate(case["marks"][:j]):
            ax.plot(m.lon, m.lat, marker="^", color="#1f3b73", markersize=11, markeredgecolor="w",
                    zorder=5)
            ax.annotate("last contact" if getattr(m, "last_contact", False) else f"radar {i + 1}",
                        (m.lon, m.lat), xytext=(6, 6), textcoords="offset points",
                        fontsize=9, color="#1f3b73", weight="bold")
        ax.plot(tl["landing_lon"], tl["landing_lat"], marker="x", color="k", markersize=12, mew=2.5,
                zorder=6)
        alon, alat = cfg.VILNIUS_AIRPORT
        ax.plot(alon, alat, marker="*", color="orange", markersize=15, markeredgecolor="k", zorder=6)
        zoom = s.get("label") == "last contact"  # tiny zone: own extent around it and the marks
        if zoom:
            zb = geom_to_lonlat(s["contours"][0.95]).bounds
            zx = [zb[0], zb[2], tl["landing_lon"]] + [m.lon for m in case["marks"][-2:]]
            zy = [zb[1], zb[3], tl["landing_lat"]] + [m.lat for m in case["marks"][-2:]]
            ax.set_xlim(min(zx) - 0.05, max(zx) + 0.05)
            ax.set_ylim(min(zy) - 0.03, max(zy) + 0.03)
        else:
            ax.set_xlim(min(xs) - pad, max(xs) + pad)
            ax.set_ylim(min(ys) - pad, max(ys) + pad)
        ax.set_aspect(1 / np.cos(np.radians(np.mean(ys))))
        ax.set_xlabel("lon")
        ax.set_ylabel("lat" if j == 0 else "")
        sub = f"80% zone {s['area80']:,.0f} km²"
        if "core50" in s:
            sub += f"  ·  50% core {s['core50']:,.0f} km²"
        if s["ess"] is not None:
            sub += f"  ·  ESS {s['ess']:.0f}"
        sub += "\ntrue landing " + ("INSIDE 80% zone" if s["hit"] else f"{s['dist_km']:.1f} km outside")
        ax.set_title(f"{titles[j]}" + ("  (zoomed)" if zoom else "") + f"\n{sub}", fontsize=11)
    handles = [plt.Rectangle((0, 0), 1, 1, color=colors[lv]) for lv in (0.5, 0.8, 0.95)]
    handles += [plt.Line2D([], [], marker="^", ls="", color="#1f3b73", markersize=9),
                plt.Line2D([], [], marker="x", ls="", color="k", markersize=9, mew=2),
                plt.Line2D([], [], marker="*", ls="", color="orange", markeredgecolor="k", markersize=11)]
    labels = ["50% zone", "80% zone", "95% zone", "radar contact (synthetic)",
              "true landing (hidden from model)", "Vilnius airport"]
    fig.legend(handles, labels, loc="lower center", ncol=6, fontsize=9, frameon=False,
               bbox_to_anchor=(0.5, 0.0))
    fig.suptitle(f"Radar assimilation, night {NIGHT}: each contact shrinks the search zone"
                 + ("   [PARTIAL: 10-04 only, launch window truncated]" if partial else ""),
                 fontsize=13, color="firebrick" if partial else "k")
    fig.tight_layout(rect=(0, 0.07, 1, 0.92))
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=dpi)


def _arg(name: str, default):
    return type(default)(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default


def validate(n: int, verbose: bool = True) -> tuple[dict, list[dict], object, object]:
    """prior with n lt particles + N_TRUTHS synthetic cases. returns (summary, cases, state0, prior)."""
    import resource

    from model import service
    from model.simulate import simulate_raw
    from model.wind import get_wind_field

    t0 = time.perf_counter()
    get_wind_field()
    wind_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    prior_sim, _, extra0, st0 = service.simulate(NIGHT, n, PRIOR_SEED)
    sim_s = time.perf_counter() - t0
    truth_sim = simulate_raw(NIGHT, n=400, seed=TRUTH_SEED, launch_window_local=st0.run_key.window_local)
    cases = []
    for k in range(N_TRUTHS):
        c = run_case(st0, prior_sim, truth_sim, 100 + k)
        c["seed"] = 100 + k
        cases.append(c)
        if verbose:
            st = c["steps"]
            line = f"  seed {100 + k}: marks={len(c['marks'])} area80 " + " -> ".join(f"{x['area80']:.0f}" for x in st)
            line += "  hit " + "/".join("Y" if x["hit"] else "n" for x in st[1:])
            line += "  ESS " + "/".join(f"{x['ess']:.0f}" for x in st[1:])
            line += "  sigma " + "/".join(f"{x['sigma']:g}" for x in st[1:])
            print(line)
    steps1 = [c["steps"][1] for c in cases]
    steps2 = [c["steps"][2] for c in cases if len(c["steps"]) > 2]
    all_steps = [x for c in cases for x in c["steps"][1:]]
    a0 = float(np.median([c["steps"][0]["area80"] for c in cases]))
    summary = {
        "n": n, "partial": bool(extra0["partial"]),
        "wind_load_s": round(wind_s, 2), "simulate_cold_s": round(sim_s, 2),
        "tracks_mb": round(prior_sim.tracks.nbytes / 1e6, 1),
        "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6, 0),  # macos: bytes
        "viability": round(float(prior_sim.meta["viability"]), 4),
        "n_cases": len(cases), "n_cases_2_marks": len(steps2), "n_steps": len(all_steps),
        "pct_steps_sigma_widened": round(100 * np.mean([bool(x["warning"]) for x in all_steps]), 1),
        "pct_mark1_widened": round(100 * np.mean([bool(x["warning"]) for x in steps1]), 1),
        "hit_rate_prior": round(float(np.mean([c["steps"][0]["hit"] for c in cases])), 3),
        "hit_rate_after_1": round(float(np.mean([x["hit"] for x in steps1])), 3),
        "hit_rate_after_2": round(float(np.mean([x["hit"] for x in steps2])), 3) if steps2 else None,
        "median_area80_prior_km2": round(a0, 1),
        "median_area80_after_1_km2": round(float(np.median([x["area80"] for x in steps1])), 1),
        "median_area80_after_2_km2": round(float(np.median([x["area80"] for x in steps2])), 1) if steps2 else None,
        "median_reduction_after_1": round(float(np.median([c["steps"][0]["area80"] / c["steps"][1]["area80"] for c in cases])), 2),
        "median_reduction_after_2": round(float(np.median([c["steps"][0]["area80"] / c["steps"][2]["area80"]
                                                           for c in cases if len(c["steps"]) > 2])), 2) if steps2 else None,
        "median_miss_km_after_1": round(float(np.median([x["dist_km"] for x in steps1 if not x["hit"]] or [0])), 2),
        "median_miss_km_after_2": round(float(np.median([x["dist_km"] for x in steps2 if not x["hit"]] or [0])), 2),
        "assimilate_s_median": round(float(np.median([x["sec"] for x in all_steps])), 2),
        "assimilate_s_max": round(float(max(x["sec"] for x in all_steps)), 2),
        "median_ess_mark1": round(float(np.median([x["ess"] for x in steps1])), 1),
    }
    return summary, cases, st0, prior_sim


def _case_json(c: dict) -> dict:
    from model.synthetic_radar import obs_to_dict

    return {
        "radar_seed": c["seed"],
        "truth_landing": [round(c["truth"]["landing_lon"], 5), round(c["truth"]["landing_lat"], 5)],
        "truth_landing_time": c["truth"]["landing_time"],
        "marks": [obs_to_dict(m) for m in c["marks"]],
        "area80_km2": [round(x["area80"], 1) for x in c["steps"]],
        "truth_inside_80": [x["hit"] for x in c["steps"]],
        "truth_dist_km": [round(x["dist_km"], 2) for x in c["steps"]],
        "ess": [x["ess"] for x in c["steps"][1:]],
        "sigma_used_km": [x["sigma"] for x in c["steps"][1:]],
        "assimilate_s": [round(x["sec"], 2) for x in c["steps"][1:]],
    }


def pick_typical(cases: list[dict]) -> dict | None:
    """2-mark case with truth inside the 80% zone after each mark, area80 after 2 closest to median."""
    two = [c for c in cases if len(c["steps"]) > 2]
    med = float(np.median([c["steps"][2]["area80"] for c in two]))
    ok = [c for c in two if c["steps"][1]["hit"] and c["steps"][2]["hit"]]
    return min(ok, key=lambda c: abs(c["steps"][2]["area80"] - med)) if ok else None


def main_model() -> int:
    n = _arg("--n", 0)
    from model import config as mcfg

    n = n or mcfg.N_DEFAULT
    print(f"== validation n={n} (prior seed {PRIOR_SEED}, truths from independent run seed {TRUTH_SEED}) ==")
    summary, cases, st0, prior_sim = validate(n)
    if summary["partial"]:
        print("*** PARTIAL: 10-04 only, launch window truncated ***")
    for k, v in summary.items():
        print(f"  {k}: {v}")

    if "--summary-json" in sys.argv:  # comparison mode: summary only
        Path(sys.argv[sys.argv.index("--summary-json") + 1]).write_text(json.dumps(summary))
        return 0

    typ = pick_typical(cases)
    out = {"night": NIGHT, "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "method": "synthetic radar: hidden truth tracks from an independent ensemble (same model and "
                     "wind), 2 contacts (first >= 5 km inside LT at float altitude, +20 min), noise "
                     "500 m / 200 m; hit = truth landing inside the posterior 80% zone",
           "summary": summary, "typical_case": _case_json(typ) if typ else None,
           "cases": [_case_json(c) for c in cases]}
    cmp_path = cfg.DATA_DIR / "out" / "filter_n_comparison_20251004.json"
    if cmp_path.exists():
        out["n_comparison"] = json.loads(cmp_path.read_text())
    path = cfg.DATA_DIR / "out" / "filter_validation_20251004.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1))
    print(f"\nwrote {path}")

    if typ:
        a = [x["area80"] for x in typ["steps"]]
        d = [x["dist_km"] for x in typ["steps"]]
        print(f"typical demo case: radar seed {typ['seed']}: area80 {a[0]:.0f} -> {a[1]:.0f} -> {a[2]:.0f} km², "
              f"truth distance to zone80 {d[0]:.1f} / {d[1]:.1f} / {d[2]:.1f} km (0 = inside)")
        png = cfg.PLOTS_DIR / "filter_demo_typical_20251004.png"
        plot_demo(typ, summary["partial"], png)
        print(f"plot: {png}")
    else:
        print("no 2-mark case with truth inside after each mark")
    return 0


def main_api() -> int:
    os.environ["MODEL_BACKEND"] = "real"
    from fastapi.testclient import TestClient
    from shapely.geometry import shape

    from api.main import app
    from api.v1 import schemas as s
    from api.v1.store import store
    from model.simulate import simulate_raw
    from model.synthetic_radar import make_synthetic_radar, obs_to_dict

    client = TestClient(app)
    r = client.post("/api/v1/simulate", json={"night": NIGHT, "n_particles": 2000, "seed": PRIOR_SEED})
    assert r.status_code == 200, r.text
    sim_id = r.json()["simulation_id"]
    res = store.get(sim_id).result
    truth_sim = simulate_raw(NIGHT, n=400, seed=TRUTH_SEED,
                             launch_window_local=res.model_state.run_key.window_local)
    marks, truth = make_synthetic_radar(res.model_state.sim(), k=2, seed=DEMO_SEED, truth_sim=truth_sim)
    print(f"/simulate -> {sim_id} (model)")
    parent = sim_id
    for i, m in enumerate(marks):
        t0 = time.perf_counter()
        r = client.post("/api/v1/assimilate", json={"simulation_id": parent, "observation": obs_to_dict(m)})
        sec = time.perf_counter() - t0
        assert r.status_code == 200, r.text
        body = r.json()
        s.AssimilationResponse.model_validate(body)
        ba = body["before_after"]
        feats = sorted(body["contours"]["features"], key=lambda f: f["properties"]["level"])
        areas = [f["properties"]["area_km2"] for f in feats]
        valid = all(shape(f["geometry"]).is_valid for f in feats)
        p = store.get(body["simulation_id"]).result.params
        print(f"/assimilate mark {i + 1}: {sec:.2f} s, {len(r.content) / 1e6:.2f} MB, "
              f"zone80 {ba['zone80_area_km2_before']} -> {ba['zone80_area_km2_after']} km² "
              f"({ba['reduction_pct']}%), areas {areas}, nested={areas[0] < areas[1] < areas[2]}, "
              f"valid={valid}, source={body['meta']['source']}, synthetic={body['meta']['synthetic']}")
        print(f"   params: ess={p['ess']} sigma_used_km={p['sigma_used_km']} n_observations="
              f"{p['n_observations']} area80 {p['area80_prior']} -> {p['area80_posterior']} "
              f"synthetic_radar={p['synthetic_radar']} warning={p['warning']}")
        parent = body["simulation_id"]  # chain: posterior becomes the prior
    return 0


if __name__ == "__main__":
    sys.exit(main_api() if "--api" in sys.argv else main_model())
