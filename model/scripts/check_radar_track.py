"""radar track validation: marks 1, 2 + last contact (start of descent), and a mark every 10 min.

same 20 hidden truths as check_filter.py (independent ensemble, radar seeds 100..119).
per step: 80% zone, 50% core, the /plan zone (zone80 <= 40 km², else core50 <= 40 km², else ~30 km²
hotspot) and whether the true landing is inside each.
usage: .venv/bin/python model/scripts/check_radar_track.py [--no-plot]
"""

from __future__ import annotations

import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from model import config as cfg

NIGHT = "2025-10-04"
TRUTH_SEED = 9999
N_TRUTHS = 20
MIN_DEPTH_KM = 5.0  # demo truth must land at least this far inside lithuania
OUT_JSON = cfg.DATA_DIR / "out" / "radar_track_validation_20251004.json"


def _inside(g_metric, lon, lat) -> bool:
    import shapely

    from model.postprocess import to_metric

    x, y = to_metric([lon], [lat])
    return bool(g_metric.contains(shapely.points(x[0], y[0])))


def run_marks(state0, prior_sim, marks, truth) -> list[dict]:
    from shapely.geometry import shape

    from model import postprocess as pp
    from model import service

    tl = (truth["landing_lon"], truth["landing_lat"])
    cm = pp.contours_metric(prior_sim)
    pz = pp.plan_zone(prior_sim, cm)
    steps = [dict(label="prior", sim=prior_sim, contours=cm, area80=pp.area_km2(cm[0.8]), core50=pp.area_km2(cm[0.5]),
                  hit=_inside(cm[0.8], *tl), hit50=_inside(cm[0.5], *tl), plan=pz["rule"], plan_km2=pz["area_km2"],
                  plan_hit=_inside(pp.to_metric_geom(pz["geometry"]), *tl), ess=None, sigma=None, warning=None, sec=0.0)]
    st = state0
    for j, m in enumerate(marks):
        t0 = time.perf_counter()
        post, _, ex, st = service.assimilate(st, m)
        sec = time.perf_counter() - t0
        cm = pp.contours_metric(post)
        pzg = pp.to_metric_geom(shape(ex["plan_zone"]["geometry"]))
        steps.append(dict(label="last contact" if m.last_contact else f"mark {j + 1}", sim=post, contours=cm,
                          area80=pp.area_km2(cm[0.8]), core50=pp.area_km2(cm[0.5]), hit=_inside(cm[0.8], *tl),
                          hit50=_inside(cm[0.5], *tl), plan=ex["plan_zone"]["rule"],
                          plan_km2=ex["plan_zone"]["area_km2"], plan_hit=_inside(pzg, *tl), ess=ex["ess"],
                          sigma=ex["sigma_used_km"], warning=ex["warning"], sec=sec))
    return steps


def _row(name, steps):
    if not steps:
        return f"| {name} | 0 | – | – | – | – | – | – |"
    md = lambda k: float(np.median([s[k] for s in steps]))
    mean = lambda k: float(np.mean([s[k] for s in steps]))
    rules = {r: sum(s["plan"] == r for s in steps) for r in ("zone80", "core50", "hotspot")}
    rule_txt = ", ".join(f"{k} {v}" for k, v in rules.items() if v)
    return (f"| {name} | {len(steps)} | {md('area80'):,.0f} | {100 * mean('hit'):.0f}% | {md('core50'):,.0f} | "
            f"{100 * mean('hit50'):.0f}% | {md('plan_km2'):,.0f} ({rule_txt}) | {100 * mean('plan_hit'):.0f}% |")


def main() -> int:
    from model import service
    from model.simulate import simulate_raw
    from model.synthetic_radar import make_synthetic_radar, obs_to_dict

    prior_sim, _, _, st0 = service.simulate(NIGHT, cfg.N_DEFAULT, cfg.SEED_SIMULATE)
    truth_sim = simulate_raw(NIGHT, n=400, seed=TRUTH_SEED, launch_window_local=st0.run_key.window_local)
    res = {"three": [], "every10": []}
    for k in range(N_TRUTHS):
        seed = 100 + k
        for variant, kw in (("three", {"k": 2, "last_contact": True}), ("every10", {"every_s": 600})):
            marks, truth = make_synthetic_radar(prior_sim, seed=seed, truth_sim=truth_sim, **kw)
            steps = run_marks(st0, prior_sim, marks, truth)
            res[variant].append(dict(seed=seed, marks=marks, truth=truth, steps=steps))
        s3 = res["three"][-1]["steps"]
        s10 = res["every10"][-1]["steps"]
        print(f"  seed {seed}: 3-mark " + " -> ".join(f"{s['area80']:.0f}" for s in s3)
              + f" | every-10 ({len(s10) - 1} marks) {s10[1]['area80']:.0f} -> {s10[-1]['area80']:.0f}"
              + f" | lc hit {s3[-1]['hit']}/{s10[-1]['hit']}", flush=True)

    hdr = ("| step | n | median area80 km² | hit80 | median core50 km² | hit50 | median /plan zone km² (rule) | "
           "hit /plan zone |\n|---|---|---|---|---|---|---|---|")
    three = res["three"]
    lc3 = [c["steps"][-1] for c in three if c["steps"][-1]["label"] == "last contact"]
    rows = [_row("prior", [c["steps"][0] for c in three]),
            _row("after mark 1", [c["steps"][1] for c in three]),
            _row("after mark 2", [s for c in three for s in c["steps"] if s["label"] == "mark 2"]),
            _row("after last contact (1, 2, LC)", lc3)]
    ev = res["every10"]
    rows10 = [_row("every 10 min: before last contact", [c["steps"][-2] for c in ev if c["steps"][-1]["label"] == "last contact" and len(c["steps"]) > 2]),
              _row("every 10 min: after last contact", [c["steps"][-1] for c in ev if c["steps"][-1]["label"] == "last contact"])]
    n_marks = [len(c["marks"]) for c in ev]
    lead = [(cfg_t(c["truth"]["landing_time"]) - c["marks"][-1].t) / 60 for c in three if c["truth"]["last_contact_index"] is not None]
    all_steps = [s for v in res.values() for c in v for s in c["steps"][1:]]
    print("\n" + hdr + "\n" + "\n".join(rows + rows10))
    print(f"\nlast contact found in {len(lc3)}/{N_TRUTHS} truths; minutes from last contact to landing: median "
          f"{np.median(lead):.1f} (min {min(lead):.1f}, max {max(lead):.1f})")
    print(f"every-10 variant: marks per truth median {np.median(n_marks):.0f} (min {min(n_marks)}, max {max(n_marks)})")
    print(f"assimilate time median {np.median([s['sec'] for s in all_steps]):.2f} s, max {max(s['sec'] for s in all_steps):.2f} s")

    demo = pick_demo(three)
    print(f"\ndemo (radar seed {demo['seed']}): truth {demo['depth_km']:.1f} km inside LT, "
          f"{demo['truth_to_core50_km']:.2f} km from the final core50 (0 = inside); " + "; ".join(
        f"{s['label']}: area80 {s['area80']:.1f} km², core50 {s['core50']:.1f} km², plan {s['plan']} {s['plan_km2']} km², "
        f"truth in 80% {s['hit']}, in plan zone {s['plan_hit']}" for s in demo["steps"]))

    def case_json(c):
        rnd = lambda k, d: None if c.get(k) is None else round(c[k], d)  # noqa: E731
        return {"radar_seed": c["seed"], "truth_depth_in_lt_km": rnd("depth_km", 1),
                "truth_to_core50_km": rnd("truth_to_core50_km", 2), "truth_landing": [round(c["truth"]["landing_lon"], 5), round(c["truth"]["landing_lat"], 5)],
                "truth_landing_time": c["truth"]["landing_time"], "marks": [obs_to_dict(m) for m in c["marks"]],
                "steps": [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in s.items()
                           if k in ("label", "area80", "core50", "hit", "hit50", "plan", "plan_km2", "plan_hit", "ess", "sigma", "warning")}
                          for s in c["steps"]]}

    OUT_JSON.write_text(json.dumps({
        "night": NIGHT, "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "method": "same 20 hidden truths as filter_validation; marks 1, 2 (first >= 5 km inside LT at float, +20 min) "
                  "+ last contact at the start of descent (h < h_float - 300 m), or a mark every 10 min until "
                  "the last contact; noise 500 m / 200 m; plan zone = zone80 if <= 40 km2, else core50 if <= 40 km2, "
                  "else 30 km2 hotspot",
        "table_markdown": hdr + "\n" + "\n".join(rows + rows10),
        "demo": case_json(demo), "three": [case_json(c) for c in three], "every10": [case_json(c) for c in ev],
    }, indent=1, default=str))
    print(f"wrote {OUT_JSON}")

    if "--no-plot" not in sys.argv:
        from check_filter import plot_demo

        case = {"steps": demo["steps"], "marks": demo["marks"], "truth": demo["truth"]}
        png = cfg.DATA_DIR / "out" / "pitch" / "filter_typical_20251004.png"
        plot_demo(case, False, png, dpi=200)
        print(f"plot: {png}")
    return 0


def pick_demo(cases: list[dict]) -> dict:
    """typical demo: marks 1, 2 and last contact; true landing inside the 80% zone at every step,
    >= MIN_DEPTH_KM inside lithuania, final core50 fully inside routing.demo_bbox ∩ LT (so /plan's
    road graph covers it); among those the closest to the median areas (sum of |log(area / median)|
    over the three marks)."""
    import shapely
    from shapely.geometry import box

    from core.config import load_params
    from model import postprocess as pp
    from model.simulate import _countries
    from model.synthetic_radar import _depth_in_lt_km

    full = [c for c in cases if [s["label"] for s in c["steps"]] == ["prior", "mark 1", "mark 2", "last contact"]]
    med = [float(np.median([c["steps"][j]["area80"] for c in full])) for j in (1, 2, 3)]
    road = pp.to_metric_geom(box(*load_params()["routing"]["demo_bbox"]).intersection(_countries()["LTU"]))
    ok = []
    for c in full:
        lon, lat = c["truth"]["landing_lon"], c["truth"]["landing_lat"]
        c["depth_km"] = float(_depth_in_lt_km([lon], [lat])[0])
        core = c["steps"][-1]["contours"][0.5]
        x, y = pp.to_metric([lon], [lat])
        c["truth_to_core50_km"] = float(core.distance(shapely.points(x[0], y[0]))) / 1000
        c["score"] = sum(abs(np.log(c["steps"][j + 1]["area80"] / med[j])) for j in range(3))
        if all(s["hit"] for s in c["steps"]) and c["depth_km"] >= MIN_DEPTH_KM and core.difference(road).area < 1.0:
            ok.append(c)
    if not ok:
        raise SystemExit("no case satisfies the demo constraints")
    return min(ok, key=lambda c: c["score"])


def cfg_t(iso: str) -> float:
    from model.wind import to_epoch

    return to_epoch(iso)


if __name__ == "__main__":
    sys.exit(main())
