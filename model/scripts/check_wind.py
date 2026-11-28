"""sanity checks and timing for model.wind; writes a 5 km quiver plot."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from model import config as cfg  # noqa: E402
from model.wind import from_epoch, get_wind_field, to_epoch  # noqa: E402

HEIGHTS = [1000, 3000, 5000, 6000]


def met_dir(u, v):
    """meteorological direction the wind blows from, degrees."""
    return (270.0 - np.degrees(np.arctan2(v, u))) % 360.0


def profile(wf, name, lon, lat, iso):
    t = to_epoch(iso)
    n = len(HEIGHTS)
    u, v = wf.uv(np.full(n, t), np.array(HEIGHTS, float), np.full(n, lon), np.full(n, lat))
    print(f"\n== {name} ({lon}, {lat}) at {iso} ==")
    print(f"  {'h m':>6} {'u m/s':>7} {'v m/s':>7} {'spd':>6} {'from°':>6}")
    for h, uu, vv in zip(HEIGHTS, u, v):
        print(f"  {h:>6} {uu:7.2f} {vv:7.2f} {np.hypot(uu, vv):6.2f} {met_dir(uu, vv):6.0f}")

    # raw grid at the nearest node for 600 / 500 hPa
    it = int(np.argmin(np.abs(wf.t - t)))
    iy = int(np.argmin(np.abs(wf.lat - lat)))
    ix = int(np.argmin(np.abs(wf.lon - lon)))
    lv = {int(p): i for i, p in enumerate(wf.levels_hpa)}
    raw = {p: (wf.u_grid[it, lv[p], iy, ix], wf.v_grid[it, lv[p], iy, ix], wf.h_grid[it, lv[p], iy, ix])
           for p in (600, 500)}
    print(f"  raw nearest node ({wf.lon[ix]:.2f}, {wf.lat[iy]:.2f}) {from_epoch(wf.t[it])}:")
    for p, (ru, rv, rh) in raw.items():
        print(f"    {p} hPa: u={ru:6.2f} v={rv:6.2f} h={rh:6.0f} m")
    i5 = HEIGHTS.index(5000)
    ok_u = min(raw[600][0], raw[500][0]) - 1e-9 <= u[i5] <= max(raw[600][0], raw[500][0]) + 1e-9
    ok_v = min(raw[600][1], raw[500][1]) - 1e-9 <= v[i5] <= max(raw[600][1], raw[500][1]) + 1e-9
    print(f"  5000 m (bilinear at point) between 600/500 hPa nearest-node: "
          f"u {'PASS' if ok_u else 'FAIL'}, v {'PASS' if ok_v else 'FAIL'}")

    # strict check exactly on the node (no horizontal interpolation involved)
    un, vn = wf.uv(np.array([wf.t[it]]), np.array([5000.0]), np.array([wf.lon[ix]]), np.array([wf.lat[iy]]))
    h6, h5 = raw[600][2], raw[500][2]
    w = (5000 - h6) / (h5 - h6)
    eu = raw[600][0] + w * (raw[500][0] - raw[600][0])
    ev = raw[600][1] + w * (raw[500][1] - raw[600][1])
    ok = abs(un[0] - eu) < 1e-6 and abs(vn[0] - ev) < 1e-6
    print(f"  on-node 5000 m: u={un[0]:.3f} v={vn[0]:.3f}, hand-computed u={eu:.3f} v={ev:.3f} "
          f"-> {'PASS' if ok else 'FAIL'}")
    return ok_u and ok_v and ok


def timing(wf, n=2000, calls=100):
    r = np.random.default_rng(0)
    t = r.uniform(wf.t_min, wf.t_max, n)
    lon = r.uniform(*wf.lon_range, n)
    lat = r.uniform(*wf.lat_range, n)
    h = r.uniform(0, 8000, n)
    wf.uv(t, h, lon, lat)  # warm-up
    t0 = time.perf_counter()
    for _ in range(calls):
        wf.uv(t, h, lon, lat)
    ms = (time.perf_counter() - t0) / calls * 1000
    print(f"\n== timing: {n} particles x {calls} calls -> {ms:.2f} ms/call "
          f"({'PASS' if ms < 20 else 'SLOW'}, target < 20 ms)")
    return ms


def edge_checks(wf):
    print("\n== edge checks ==")
    t = np.array([wf.t_min])
    lo = wf.uv(t, np.array([-500.0]), np.array([25.0]), np.array([55.0]))
    l0 = wf.uv(t, np.array([0.0]), np.array([25.0]), np.array([55.0]))
    hi = wf.uv(t, np.array([20000.0]), np.array([25.0]), np.array([55.0]))
    print(f"  below lowest level: h=-500 {lo[0][0]:.2f},{lo[1][0]:.2f} == h=0 {l0[0][0]:.2f},{l0[1][0]:.2f}")
    print(f"  above highest level h=20 km: u={hi[0][0]:.2f} v={hi[1][0]:.2f}")
    wf.uv(np.full(3, wf.t_min), np.full(3, 3000.0), np.array([22.0, 25.0, 30.0]), np.array([55.0, 55.0, 57.0]))
    print(f"  clipped points (expect 2): {wf.last_n_clipped}")
    try:
        wf.uv(np.array([wf.t_max + 3600]), np.array([3000.0]), np.array([25.0]), np.array([55.0]))
        print("  out-of-range time: NO ERROR (FAIL)")
    except ValueError as e:
        print(f"  out-of-range time -> ValueError: {e}")


def plot(wf, iso="2025-10-04T18:00:00Z", h=5000.0):
    import geopandas as gpd
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    lon2, lat2 = np.meshgrid(wf.lon, wf.lat)
    n = lon2.size
    u, v = wf.uv(np.full(n, to_epoch(iso)), np.full(n, h), lon2.ravel(), lat2.ravel())
    u, v = u.reshape(lon2.shape), v.reshape(lon2.shape)
    spd = np.hypot(u, v)

    fig, ax = plt.subplots(figsize=(9, 7))
    pc = ax.pcolormesh(lon2, lat2, spd, cmap="viridis", shading="auto", alpha=0.6)
    fig.colorbar(pc, ax=ax, label="wind speed at 5 km (m/s)")
    q = ax.quiver(lon2, lat2, u, v, scale=400, width=0.003)
    ax.quiverkey(q, 0.9, 1.02, 20, "20 m/s", labelpos="E")
    borders = cfg.BORDERS_DIR / "lt_by.geojson"
    if borders.exists():
        gpd.read_file(borders).boundary.plot(ax=ax, color="crimson", linewidth=1.2)
    alon, alat = cfg.VILNIUS_AIRPORT
    ax.plot(alon, alat, marker="*", color="orange", markersize=16, markeredgecolor="k", label="Vilnius airport")
    ax.set_xlim(*wf.lon_range)
    ax.set_ylim(*wf.lat_range)
    ax.set_aspect(1 / np.cos(np.radians(np.mean(wf.lat_range))))
    ax.set_xlabel("lon")
    ax.set_ylabel("lat")
    ax.set_title(f"ERA5 wind at {h / 1000:.0f} km, {iso}")
    ax.legend(loc="lower left")
    cfg.PLOTS_DIR.mkdir(parents=True, exist_ok=True)
    out = cfg.PLOTS_DIR / "wind_5km_20251004T18.png"
    fig.savefig(out, dpi=130, bbox_inches="tight")
    print(f"\n== plot: {out}")
    return out


def main() -> int:
    t0 = time.perf_counter()
    wf = get_wind_field()
    print(f"loaded in {time.perf_counter() - t0:.2f} s: {wf}")
    print("files:", [f.name for f in wf.files])
    ok = profile(wf, "Vilnius airport", *cfg.VILNIUS_AIRPORT, "2025-10-04T18:00:00Z")
    ok &= profile(wf, "border near Medininkai", 25.75, 54.53, "2025-10-04T15:00:00Z")
    edge_checks(wf)
    timing(wf)
    plot(wf)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
