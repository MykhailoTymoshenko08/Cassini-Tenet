"""run the wind-conditioned monte carlo once, print validation diagnostics, save a plot."""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from model import config as cfg  # noqa: E402
from model.simulate import (  # noqa: E402
    PARTIAL_LABEL, PARTIAL_WINDOW_LOCAL, STATUS_NAMES, _airport_km, border_distance_km,
    launch_polygon_lonlat, needs_partial_window, simulate_raw,
)
from model.wind import from_epoch, get_wind_field  # noqa: E402

STATUS_COLORS = ["#d62728", "#1f77b4", "#7f7f7f", "#9467bd", "#ff7f0e", "#2ca02c"]


def local(t: float) -> str:
    return datetime.fromtimestamp(t, ZoneInfo(cfg.LOCAL_TZ)).strftime("%Y-%m-%d %H:%M %Z")


def pct(a, qs=(10, 50, 90)) -> str:
    return " ".join(f"p{q}={v:.1f}" for q, v in zip(qs, np.percentile(a, qs))) if len(a) else "n/a"


def nearest_by_town(lon: float, lat: float) -> str:
    path = cfg.BORDERS_DIR / "towns_lt_by.geojson"
    if not path.exists():
        return "n/a (run download_borders.py)"
    import geopandas as gpd

    t = gpd.read_file(path)
    t = t[t["adm0_a3"] == "BLR"].to_crs(cfg.AREA_CRS)
    p = gpd.GeoSeries(gpd.points_from_xy([lon], [lat]), crs="EPSG:4326").to_crs(cfg.AREA_CRS).iloc[0]
    d = t.distance(p) / 1000
    i = d.idxmin()
    return f"{t.loc[i, 'name']} ({d[i]:.0f} km, natural earth 10m towns only)"


def plot(r, pct_air: float, out: Path, banner: str | None = None) -> None:
    import geopandas as gpd
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    m = r.meta
    fig, ax = plt.subplots(figsize=(10, 8))
    gpd.read_file(cfg.BORDERS_DIR / "lt_by.geojson").boundary.plot(ax=ax, color="k", linewidth=0.9)
    gpd.GeoSeries([launch_polygon_lonlat()]).boundary.plot(ax=ax, color="purple", lw=1.0, ls="--")

    # launch attempts: non-viable faint, viable green ("where launching works tonight")
    viable = m["all_status"] == 0
    ax.scatter(m["all_launch_lon"][~viable], m["all_launch_lat"][~viable], s=1, color="#c7c7c7",
               alpha=0.5, label=f"launch, not viable ({(~viable).sum()})", zorder=2)
    ax.scatter(r.launch_lon, r.launch_lat, s=2, color="#2ca02c", alpha=0.8,
               label=f"launch, viable ({r.n})", zorder=3)

    rng = np.random.default_rng(0)
    for i in rng.choice(r.n, size=min(60, r.n), replace=False):
        tr = r.tracks[i]
        ok = ~np.isnan(tr[:, 0])
        ax.plot(tr[ok, 0], tr[ok, 1], lw=0.5, alpha=0.6, color="#d62728")
    for code, name in enumerate(STATUS_NAMES):
        sel = r.status == code
        if sel.any():
            ax.scatter(r.end_lon[sel], r.end_lat[sel], s=3, color=STATUS_COLORS[code],
                       label=f"{name} ({sel.sum()})", zorder=4)

    alon, alat = cfg.VILNIUS_AIRPORT
    ang = np.linspace(0, 2 * np.pi, 200)
    rad = cfg.AIRPORT_BUFFER_KM * 1000 / 111320
    ax.plot(alon + rad * np.cos(ang) / np.cos(np.radians(alat)), alat + rad * np.sin(ang),
            color="orange", lw=1.5, zorder=5)
    ax.plot(alon, alat, marker="*", color="orange", markersize=16, markeredgecolor="k", zorder=6)
    ax.plot([], [], marker="*", ls="", color="orange", markeredgecolor="k", markersize=9,
            label="Vilnius airport + 10 km")
    ax.plot([], [], color="purple", ls="--", label="launch polygon (BY, 15 km)")

    ax.set_xlim(cfg.LON_MIN, cfg.LON_MAX)
    ax.set_ylim(cfg.LAT_MIN, cfg.LAT_MAX)
    ax.set_aspect(1 / np.cos(np.radians((cfg.LAT_MIN + cfg.LAT_MAX) / 2)))
    ax.set_xlabel("lon")
    ax.set_ylabel("lat")
    p = r.params
    ax.set_title(f"{r.date} night, n={r.n} LT landings of {m['n_launched_total']} launched "
                 f"(viability {100 * m['viability']:.1f}%)\nt_float lognormal median="
                 f"{p['t_float_median_s']:.0f} s σ={p['t_float_sigma']}; LT tracks within "
                 f"{cfg.AIRPORT_BUFFER_KM} km of airport: {pct_air:.1f}%"
                 + (f"\n{banner}" if banner else ""), fontsize=11,
                 color="firebrick" if banner else "k")
    leg = ax.legend(loc="lower right", fontsize=8)
    for hnd in leg.legend_handles:  # enlarge the tiny dots in the legend only
        if hasattr(hnd, "set_sizes"):
            hnd.set_sizes([25])
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=130, bbox_inches="tight")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="2025-10-04")
    ap.add_argument("--n", type=int, default=2000)
    ap.add_argument("--unconditioned", action="store_true", help="debug: keep every particle")
    args = ap.parse_args()

    wf = get_wind_field()
    print(f"wind: {from_epoch(wf.t_min)} .. {from_epoch(wf.t_max)} ({[f.name for f in wf.files]})")
    window = PARTIAL_WINDOW_LOCAL if needs_partial_window(args.date, wf) else None
    if window:
        print(f"*** {PARTIAL_LABEL} (launch {window[0]}-{window[1]} local) ***")
    r = simulate_raw(args.date, n=args.n, seed=42, launch_window_local=window,
                     conditioned=not args.unconditioned)
    m = r.meta
    print(f"params: t_float median={r.params['t_float_median_s']} s sigma={r.params['t_float_sigma']}, "
          f"conditioned={m['conditioned']}")
    print(f"runtime: {r.runtime_s:.2f} s, batches={m['batches']}, steps={r.times.size}, "
          f"tracks {r.tracks.shape} {r.tracks.nbytes / 1e6:.0f} MB")
    print(f"launched {m['n_launched_total']}, landed in LT {m['n_lt_total']} -> viability "
          f"{100 * m['viability']:.1f}%, kept {r.n}" + (f", SHORTFALL {m['shortfall']}" if m["shortfall"] else ""))

    print("\nstatus counts, all launched:")
    for k, v in r.counts(all_launched=True).items():
        print(f"  {k:<13} {v:>6}  {100 * v / m['n_launched_total']:5.1f}%")

    lt = r.status == 0
    print("\n== validation (LT landings) ==")
    pct_air = 100 * (r.min_airport_km[lt] <= cfg.AIRPORT_BUFFER_KM).mean() if lt.any() else 0.0
    print(f"LT tracks ever within {cfg.AIRPORT_BUFFER_KM} km of Vilnius airport: {pct_air:.1f}% "
          f"(airport was closed this night -> expect clearly non-zero)")
    print(f"closest approach to airport (km): {pct(r.min_airport_km[lt])}")
    print(f"LT landing distance to airport (km): {pct(_airport_km(r.end_lon[lt], r.end_lat[lt]))}")
    print(f"LT landing distance to border (km):  {pct(border_distance_km(r.end_lon[lt], r.end_lat[lt]))}")
    clon, clat = float(np.mean(r.launch_lon[lt])), float(np.mean(r.launch_lat[lt]))
    print(f"top launch area: centroid of viable launches ({clon:.3f}, {clat:.3f}); "
          f"nearest BY town: {nearest_by_town(clon, clat)}")
    print(f"viable launch lon range p10..p90: {np.percentile(r.launch_lon[lt], 10):.2f}.."
          f"{np.percentile(r.launch_lon[lt], 90):.2f}, lat {np.percentile(r.launch_lat[lt], 10):.2f}.."
          f"{np.percentile(r.launch_lat[lt], 90):.2f}")
    print(f"launch time (local): {local(r.launch_time.min())} .. {local(r.launch_time.max())}")
    fl = (r.end_time - r.launch_time)[lt] / 3600
    print(f"flight duration of LT landings (h): {pct(fl)}")
    print(f"last landing: {from_epoch(np.nanmax(r.end_time))}")

    out = cfg.PLOTS_DIR / f"sim_{args.date.replace('-', '')}.png"
    plot(r, pct_air, out, PARTIAL_LABEL if window else None)
    print(f"\nplot: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
