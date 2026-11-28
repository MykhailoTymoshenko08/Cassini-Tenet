"""sanity check of the back-trajectory direction for the demo find.

prints the mean wind at 4-6 km along the backward tracks, checks that the launch area lies upwind of
the find and that every track segment moves with the local wind (catches u/v sign, time direction
and lon/lat order bugs). plot: out/backtrack_check.png.
usage: .venv/bin/python model/scripts/check_backtrack_direction.py [--out out/backtrack_check.png]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from model import config as cfg  # noqa: E402

M_PER_DEG = 111320.0
HEIGHTS_M = (4000.0, 5000.0, 6000.0)


def bearing_deg(lon0, lat0, lon1, lat1) -> np.ndarray:
    """initial bearing 0 = north, 90 = east (local flat approximation, fine at tens of km)."""
    dx = (np.asarray(lon1) - lon0) * np.cos(np.radians((np.asarray(lat1) + lat0) / 2))
    dy = np.asarray(lat1) - lat0
    return np.degrees(np.arctan2(dx, dy)) % 360


def angdiff(a, b) -> np.ndarray:
    return np.abs((np.asarray(a) - np.asarray(b) + 180) % 360 - 180)


def demo_find() -> tuple[float, float, float]:
    from model.wind import to_epoch

    m = json.loads((ROOT / "demo_cache/20251004/manifest.json").read_text())
    f = next(s for s in m["steps"] if s["name"] == "backtrack")["request"]["find"]
    return f["lon"], f["lat"], to_epoch(f["time"])


def main() -> int:
    from model.backtrack import backtrack
    from model.wind import from_epoch, get_wind_field

    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=ROOT / "out" / "backtrack_check.png")
    a = ap.parse_args()

    wf = get_wind_field()
    flon, flat, t_find = demo_find()
    bt = backtrack(flon, flat, t_find, n=cfg.N_DEFAULT, seed=cfg.SEED_BACKTRACK)
    p = bt.params
    print(f"find ({flon}, {flat}) {from_epoch(t_find)}: area80 {p['area80_km2']} km², centroid {p['launch_centroid']}, "
          f"{p['centroid_to_border_km']} km inside belarus, nearest town {p['nearest_by_town']['name']}")

    # time direction: launches precede landings, track times run forward (launch -> find)
    assert (bt.launch_time < bt.landing_time).all(), "launch after landing: time direction bug"
    tr = bt.tracks_sample
    assert all(np.all(np.diff(t["times"]) > 0) for t in tr), "track times not increasing"

    # mean wind at 4-6 km over the backward tracks
    pts = np.array([(lo, la, tt) for t in tr for (lo, la), tt in zip(t["coordinates"], t["times"])])
    us, vs = [], []
    for h in HEIGHTS_M:
        u, v = wf.uv(pts[:, 2], np.full(len(pts), h), pts[:, 0], pts[:, 1])
        us.append(u), vs.append(v)
    u, v = np.concatenate(us), np.concatenate(vs)
    mu, mv = float(u.mean()), float(v.mean())
    speed = float(np.hypot(mu, mv))
    to_dir = float(np.degrees(np.arctan2(mu, mv)) % 360)  # where the wind blows to
    from_dir = (to_dir + 180) % 360  # meteorological: where it comes from
    print(f"mean wind 4-6 km over {len(tr)} backward tracks ({len(pts)} points x {len(HEIGHTS_M)} levels): "
          f"{speed:.1f} m/s from {from_dir:.0f}° (blowing to {to_dir:.0f}°); "
          f"mean point speed {float(np.hypot(u, v).mean()):.1f} m/s")

    # launch area must lie upwind: bearing find -> launch close to the wind's 'from' direction
    clon, clat = p["launch_centroid"]
    dlon, dlat = p["launch_centre_dense"]
    b_c = float(bearing_deg(flon, flat, clon, clat))
    b_d = float(bearing_deg(flon, flat, dlon, dlat))
    b_all = bearing_deg(flon, flat, bt.launch_lon, bt.launch_lat)
    share_upwind = float(bt.weight @ (angdiff(b_all, from_dir) < 60))
    print(f"bearing find -> launch centroid {b_c:.0f}° (densest area {b_d:.0f}°); wind from {from_dir:.0f}°: "
          f"difference {float(angdiff(b_c, from_dir)):.0f}° / {float(angdiff(b_d, from_dir)):.0f}°; "
          f"{100 * share_upwind:.0f}% of launch weight within ±60° of upwind")

    # segment check: each forward track step moves with the local wind at 5 km
    seg_d, seg_w = [], []
    for t in tr:
        c = np.array(t["coordinates"])
        tt = np.array(t["times"], float)
        mid = (c[1:] + c[:-1]) / 2
        hdg = bearing_deg(c[:-1, 0], c[:-1, 1], c[1:, 0], c[1:, 1])
        uu, vv = wf.uv((tt[1:] + tt[:-1]) / 2, np.full(len(mid), 5000.0), mid[:, 0], mid[:, 1])
        seg_d += list(angdiff(hdg, np.degrees(np.arctan2(uu, vv)) % 360))
        seg_w += list(np.hypot(uu, vv))
    seg_d = np.array(seg_d)
    fast = np.array(seg_w) > 5  # direction is only meaningful where the wind is not calm
    print(f"track segments vs local 5 km wind: median heading error {np.median(seg_d[fast]):.0f}°, "
          f"{100 * np.mean(seg_d[fast] < 45):.0f}% within 45° ({fast.sum()} segments with wind > 5 m/s)")

    disp = float(np.hypot((flon - clon) * M_PER_DEG * np.cos(np.radians(flat)), (flat - clat) * M_PER_DEG) / 1000)
    print(f"launch centroid -> find: {disp:.0f} km; median flight {p['flight_h_median']} h "
          f"=> mean drift speed {disp / p['flight_h_median'] / 3.6:.1f} m/s (incl. ascent and descent in slower low-level wind)")

    ok = angdiff(b_c, from_dir) < 45 and np.median(seg_d[fast]) < 30
    print("RESULT:", "consistent: the launch area is upwind and tracks follow the wind" if ok else "INCONSISTENT")
    plot(bt, wf, (flon, flat, t_find), (mu, mv, from_dir, speed), a.out)
    print(f"plot: {a.out}")
    return 0 if ok else 1


def plot(bt, wf, find, wind, out: Path) -> None:
    import geopandas as gpd
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    flon, flat, t_find = find
    mu, mv, from_dir, speed = wind
    fig, ax = plt.subplots(figsize=(10, 8.5))
    gpd.read_file(cfg.BORDERS_DIR / "lt_by.geojson").boundary.plot(ax=ax, color="k", lw=1.0, zorder=3)
    cl = bt.contours_lonlat()
    for lv, col in ((0.8, "#8fb8de"), (0.5, "#2b6cb0")):
        gpd.GeoSeries([cl[lv]]).plot(ax=ax, color=col, alpha=0.85, edgecolor="#1a365d", linewidth=0.4, zorder=2)
        ax.fill([], [], color=col, label=f"{int(lv * 100)}% launch zone")
    for t in bt.tracks_sample:
        c = np.array(t["coordinates"])
        ax.plot(c[:, 0], c[:, 1], color="#7b341e", lw=0.6, alpha=0.6, zorder=4)
    ax.plot([], [], color="#7b341e", lw=0.8, label="backward tracks (launch -> find)")
    lon_all = np.r_[[x for t in bt.tracks_sample for x, _ in t["coordinates"]], flon]
    lat_all = np.r_[[y for t in bt.tracks_sample for _, y in t["coordinates"]], flat]
    x0, x1 = lon_all.min() - 0.25, lon_all.max() + 0.25
    y0, y1 = lat_all.min() - 0.2, lat_all.max() + 0.2
    # wind at 5 km at the median track time
    t_mid = float(np.median([tt for t in bt.tracks_sample for tt in t["times"]]))
    gx, gy = np.meshgrid(np.linspace(x0, x1, 14), np.linspace(y0, y1, 12))
    u, v = wf.uv(np.full(gx.size, t_mid), np.full(gx.size, 5000.0), gx.ravel(), gy.ravel())
    ax.quiver(gx.ravel(), gy.ravel(), u / np.cos(np.radians(gy.ravel())), v, color="#4a5568", alpha=0.7,
              width=0.0025, zorder=5, label="wind at 5 km (median track time)")
    ax.plot(flon, flat, "X", ms=14, color="#c0392b", mec="w", zorder=7, label="find")
    clon, clat = bt.params["launch_centroid"]
    ax.plot(clon, clat, "o", ms=9, color="#1a365d", mec="w", zorder=7, label="launch centroid")
    ax.annotate("", xy=(clon, clat), xytext=(flon, flat), zorder=6,
                arrowprops=dict(arrowstyle="->", color="#1a365d", lw=1.5, ls="--"))
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect(1 / np.cos(np.radians((y0 + y1) / 2)))
    ax.set_title(f"backtrack direction check: mean wind 4-6 km {speed:.1f} m/s from {from_dir:.0f}°\n"
                 f"launch area should lie upwind (dashed arrow find -> launch)")
    ax.set_xlabel("lon")
    ax.set_ylabel("lat")
    ax.legend(loc="lower right", fontsize=8)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=130, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    sys.exit(main())
