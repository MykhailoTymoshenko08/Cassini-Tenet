"""backtrack of the demo find against its synthetic ground truth.

the demo find is the landing of a balloon from the independent truth ensemble (seed 9999), picked by
the radar-track demo (radar seed 108). prints its true launch point and time, the distance from the
true launch to the backtrack centroid, whether it lies inside the 50/80% launch contours, the model's
launch prior around it, and the hourly wind at 1.5-5.5 km over the night.
usage: .venv/bin/python model/scripts/check_backtrack_truth.py
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from model import config as cfg  # noqa: E402

NIGHT = "2025-10-04"
TRUTH_SEED = 9999
HEIGHTS_M = (1500.0, 2500.0, 3500.0, 4500.0, 5500.0)
ASHMYANY = (25.938, 54.425)  # lon, lat


def km(lon0, lat0, lon1, lat1) -> float:
    return float(np.hypot((lon1 - lon0) * 111.32 * np.cos(np.radians((lat0 + lat1) / 2)), (lat1 - lat0) * 111.32))


def main() -> int:
    import shapely

    from model import postprocess as pp
    from model import service
    from model.backtrack import backtrack, nearest_by_town
    from model.simulate import border_distance_km, simulate_raw
    from model.synthetic_radar import make_synthetic_radar
    from model.wind import from_epoch, get_wind_field, to_epoch

    tz = ZoneInfo(cfg.LOCAL_TZ)
    demo = json.loads((ROOT / "data/out/radar_track_validation_20251004.json").read_text())["demo"]
    m = json.loads((ROOT / "demo_cache/20251004/manifest.json").read_text())
    find = next(s for s in m["steps"] if s["name"] == "backtrack")["request"]["find"]

    # the truth balloon behind the demo find
    prior, _, _, st0 = service.simulate(NIGHT, cfg.N_DEFAULT, cfg.SEED_SIMULATE)
    truth_sim = simulate_raw(NIGHT, n=400, seed=TRUTH_SEED, launch_window_local=st0.run_key.window_local)
    _, truth = make_synthetic_radar(prior, k=2, seed=demo["radar_seed"], truth_sim=truth_sim, last_contact=True)
    i = truth["index"]
    tl_lon, tl_lat, tl_t = float(truth_sim.launch_lon[i]), float(truth_sim.launch_lat[i]), float(truth_sim.launch_time[i])
    land_lon, land_lat, land_t = float(truth_sim.end_lon[i]), float(truth_sim.end_lat[i]), float(truth_sim.end_time[i])
    loc = lambda t: datetime.fromtimestamp(t, tz).strftime("%H:%M")  # noqa: E731
    town = nearest_by_town(tl_lon, tl_lat)
    print(f"truth balloon #{i} of the seed-{TRUTH_SEED} ensemble (radar seed {demo['radar_seed']}):")
    print(f"  true launch  {tl_lat:.5f} N {tl_lon:.5f} E at {from_epoch(tl_t)} ({loc(tl_t)} local); "
          f"{float(border_distance_km(np.array([tl_lon]), np.array([tl_lat]))[0]):.1f} km from the border, "
          f"nearest town {town['name']} {town['distance_km']} km; {km(*ASHMYANY, tl_lon, tl_lat):.0f} km from Ashmyany")
    print(f"  true landing {land_lat:.5f} N {land_lon:.5f} E at {from_epoch(land_t)} ({loc(land_t)} local); "
          f"flight {(land_t - tl_t) / 3600:.2f} h, float {truth_sim.t_float[i] / 60:.0f} min at {truth_sim.h_float[i]:.0f} m")
    print(f"  demo find    {find['lat']} N {find['lon']} E at {find['time']} "
          f"({km(land_lon, land_lat, find['lon'], find['lat']) * 1000:.0f} m from the true landing)")

    # backtrack exactly as the demo (n, seed) and with other seeds
    t_find = to_epoch(find["time"])
    for seed in (cfg.SEED_BACKTRACK, 2, 3):
        bt = backtrack(find["lon"], find["lat"], t_find, n=cfg.N_DEFAULT, seed=seed)
        x, y = pp.to_metric([tl_lon], [tl_lat])
        pt = shapely.points(x[0], y[0])
        cl = bt.params["launch_centroid"]
        dc = bt.params["launch_centre_dense"]
        inside = {lv: bool(bt.contours_m[lv].contains(pt)) for lv in (0.5, 0.8, 0.95)}
        dist = {lv: 0.0 if inside[lv] else float(bt.contours_m[lv].distance(pt)) / 1000 for lv in (0.5, 0.8)}
        tw = bt.weight @ (np.abs(bt.launch_time - tl_t) < 1800)
        print(f"backtrack seed {seed}: centroid {cl[1]:.4f} N {cl[0]:.4f} E -> true launch {km(cl[0], cl[1], tl_lon, tl_lat):.1f} km; "
              f"densest centre {dc[1]:.4f} N {dc[0]:.4f} E -> {km(dc[0], dc[1], tl_lon, tl_lat):.1f} km; "
              f"inside 50% {inside[0.5]} ({dist[0.5]:.1f} km), 80% {inside[0.8]} ({dist[0.8]:.1f} km), 95% {inside[0.95]}; "
              f"area80 {bt.params['area80_km2']} km²; weight of launches within ±30 min of the true time {tw:.2f}")

    # where the model launches balloons at all (prior): the truth ensemble's launch points
    lt = truth_sim.status == 0  # landed in lt
    d_ash = np.array([km(*ASHMYANY, a, b) for a, b in zip(truth_sim.launch_lon[lt], truth_sim.launch_lat[lt])])
    print(f"truth ensemble launches that landed in LT: {lt.sum()}; lon {truth_sim.launch_lon[lt].min():.2f}..{truth_sim.launch_lon[lt].max():.2f}, "
          f"lat {truth_sim.launch_lat[lt].min():.2f}..{truth_sim.launch_lat[lt].max():.2f}; within 30 km of Ashmyany {np.mean(d_ash < 30):.0%}")
    print(f"launch prior (params.yaml): band {cfg.LAUNCH_BUFFER_KM} km on the Belarus side of the border inside "
          f"lon {cfg.LAUNCH_SEGMENT_BBOX['lon']}, lat {cfg.LAUNCH_SEGMENT_BBOX['lat']}, {cfg.LAUNCH_LOCAL_START}-{cfg.LAUNCH_LOCAL_END} local")

    # hourly wind at 1.5-5.5 km along the truth track region (launch -> landing midpoint) and over the band
    wf = get_wind_field()
    mid = ((tl_lon + land_lon) / 2, (tl_lat + land_lat) / 2)
    start = datetime.fromisoformat(NIGHT).replace(hour=17, tzinfo=tz)
    print(f"\nhourly wind, vector mean over {[h / 1000 for h in HEIGHTS_M]} km, at the truth track midpoint "
          f"{mid[1]:.3f} N {mid[0]:.3f} E (direction = where it blows FROM):")
    print("| local | UTC | from ° | speed m/s | per level from°/speed |")
    print("|---|---|---|---|---|")
    for k in range(12):
        t = (start + timedelta(hours=k)).timestamp()
        if not (wf.t_min <= t <= wf.t_max):
            continue
        u, v = wf.uv(np.full(len(HEIGHTS_M), t), np.array(HEIGHTS_M), np.full(len(HEIGHTS_M), mid[0]), np.full(len(HEIGHTS_M), mid[1]))
        mu, mv = float(u.mean()), float(v.mean())
        per = ", ".join(f"{(np.degrees(np.arctan2(a, b)) + 180) % 360:.0f}/{np.hypot(a, b):.0f}" for a, b in zip(u, v))
        print(f"| {datetime.fromtimestamp(t, tz):%H:%M} | {from_epoch(t)[11:16]} | {(np.degrees(np.arctan2(mu, mv)) + 180) % 360:.0f} | "
              f"{np.hypot(mu, mv):.1f} | {per} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
