"""particle-filter validation with synthetic radar.

model level (+ plot):  .venv/bin/python model/scripts/check_filter.py
backend end-to-end:    uv run python model/scripts/check_filter.py --api
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from model import config as cfg  # noqa: E402

NIGHT = "2025-10-04"
N = 2000
PRIOR_SEED = 42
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


def plot_demo(case: dict, partial: bool, out: Path) -> None:
    import geopandas as gpd
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from model.postprocess import geom_to_lonlat

    borders = gpd.read_file(cfg.BORDERS_DIR / "lt_by.geojson")
    titles = ["prior (no radar)", "after radar mark 1", "after radar mark 2"]
    colors = {0.95: "#fde0c5", 0.8: "#f4a261", 0.5: "#c0392b"}
    steps = case["steps"]
    fig, axes = plt.subplots(1, len(steps), figsize=(6.2 * len(steps), 6.6), sharex=True, sharey=True)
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
            ax.annotate(f"radar {i + 1}", (m.lon, m.lat), xytext=(6, 6), textcoords="offset points",
                        fontsize=9, color="#1f3b73", weight="bold")
        ax.plot(tl["landing_lon"], tl["landing_lat"], marker="x", color="k", markersize=12, mew=2.5,
                zorder=6)
        alon, alat = cfg.VILNIUS_AIRPORT
        ax.plot(alon, alat, marker="*", color="orange", markersize=15, markeredgecolor="k", zorder=6)
        ax.set_xlim(min(xs) - pad, max(xs) + pad)
        ax.set_ylim(min(ys) - pad, max(ys) + pad)
        ax.set_aspect(1 / np.cos(np.radians(np.mean(ys))))
        ax.set_xlabel("lon")
        ax.set_ylabel("lat" if j == 0 else "")
        sub = f"80% zone {s['area80']:,.0f} km²"
        if s["ess"] is not None:
            sub += f"  ·  ESS {s['ess']:.0f}"
        sub += "\ntrue landing " + ("INSIDE 80% zone" if s["hit"] else f"{s['dist_km']:.1f} km outside")
        ax.set_title(f"{titles[j]}\n{sub}", fontsize=11)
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
    fig.tight_layout(rect=(0, 0.07, 1, 0.95))
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=130)


def main_model() -> int:
    from model import service
    from model.simulate import simulate_raw
    from model.synthetic_radar import obs_to_dict

    t0 = time.perf_counter()
    prior_sim, _, extra0, st0 = service.simulate(NIGHT, N, PRIOR_SEED)
    print(f"prior: n={N} seed={PRIOR_SEED} ({time.perf_counter() - t0:.2f} s), partial={extra0['partial']}")
    if extra0["partial"]:
        print("*** PARTIAL: 10-04 only, launch window truncated ***")
    truth_sim = simulate_raw(NIGHT, n=400, seed=TRUTH_SEED, launch_window_local=st0.run_key.window_local,
                             store_tracks=True)
    print(f"truth ensemble: independent run seed={TRUTH_SEED}, {truth_sim.n} lt-landed tracks\n")

    # --- demo case ---
    demo_seed = int(sys.argv[sys.argv.index("--demo-seed") + 1]) if "--demo-seed" in sys.argv else DEMO_SEED
    demo = run_case(st0, prior_sim, truth_sim, demo_seed)
    tl = demo["truth"]
    print(f"== demo case (radar seed {demo_seed}) ==")
    print(f"truth landing ({tl['landing_lon']:.4f}, {tl['landing_lat']:.4f}) at {tl['landing_time']}")
    for i, m in enumerate(demo["marks"]):
        print(f"  mark {i + 1}: {obs_to_dict(m)}")
    names = ["prior", "after mark 1", "after mark 2"]
    for name, s in zip(names, demo["steps"]):
        extra = "" if s["ess"] is None else (f"  ESS={s['ess']:.0f} sigma={s['sigma']} km "
                                              f"runtime={s['sec']:.2f} s" + (f"  WARNING: {s['warning']}"
                                                                             if s["warning"] else ""))
        print(f"  {name:<13} area80={s['area80']:8.1f} km²  truth->zone80 {s['dist_km']:.1f} km"
              f" ({'inside' if s['hit'] else 'outside'}){extra}")

    # --- 20 random truths ---
    print(f"\n== {N_TRUTHS} random truths (radar seeds 100..{99 + N_TRUTHS}) ==")
    rows = []
    for k in range(N_TRUTHS):
        c = run_case(st0, prior_sim, truth_sim, 100 + k)
        rows.append(c)
        s = c["steps"]
        line = f"  seed {100 + k}: marks={len(c['marks'])} area80 " + " -> ".join(f"{x['area80']:.0f}" for x in s)
        line += "  hit " + "/".join("Y" if x["hit"] else "n" for x in s[1:])
        line += "  ESS " + "/".join(f"{x['ess']:.0f}" for x in s[1:])
        if any(x["warning"] for x in s[1:]):
            line += "  (sigma widened)"
        print(line)
    a0 = np.array([c["steps"][0]["area80"] for c in rows])
    s1 = [c["steps"][1] for c in rows]
    s2 = [c["steps"][2] for c in rows if len(c["steps"]) > 2]
    a1 = np.array([s["area80"] for s in s1])
    a2 = np.array([s["area80"] for s in s2])
    print(f"\nhit rate truth in posterior 80% zone: after 1 mark {np.mean([s['hit'] for s in s1]):.0%} "
          f"({len(s1)} cases), after 2 marks {np.mean([s['hit'] for s in s2]):.0%} ({len(s2)} cases "
          f"with a 2nd mark)")
    print(f"prior hit rate (sanity): {np.mean([c['steps'][0]['hit'] for c in rows]):.0%}")
    print(f"median area80: prior {np.median(a0):.0f} km², after 1 {np.median(a1):.0f} km², "
          f"after 2 {np.median(a2):.0f} km²")
    print(f"median reduction factor: after 1 x{np.median(a0 / a1):.1f}, after 2 "
          f"x{np.median([c['steps'][0]['area80'] / c['steps'][2]['area80'] for c in rows if len(c['steps']) > 2]):.1f}")
    print(f"median miss distance when outside: after 1 "
          f"{np.median([s['dist_km'] for s in s1 if not s['hit']] or [0]):.1f} km, after 2 "
          f"{np.median([s['dist_km'] for s in s2 if not s['hit']] or [0]):.1f} km")
    secs = [s["sec"] for c in rows for s in c["steps"][1:]]
    print(f"assimilate runtime: median {np.median(secs):.2f} s, max {max(secs):.2f} s (target < 3 s)")
    print(f"sigma widened in {sum(bool(s['warning']) for c in rows for s in c['steps'][1:])} of {len(secs)} steps")

    suffix = "" if demo_seed == DEMO_SEED else f"_seed{demo_seed}"
    png = cfg.PLOTS_DIR / f"filter_demo_20251004{suffix}.png"
    plot_demo(demo, extra0["partial"], png)
    print(f"\nplot: {png}")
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
    r = client.post("/api/v1/simulate", json={"night": NIGHT, "n_particles": N, "seed": PRIOR_SEED})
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
