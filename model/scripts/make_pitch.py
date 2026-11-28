"""pitch visuals for 2025-10-04 at 200 dpi -> data/out/pitch/.

zones (prior), filter typical 4-panel (marks 1, 2, last contact), backtrack demo, animated gif of 40 tracks over the night.
usage: .venv/bin/python model/scripts/make_pitch.py   (needs data/era5, data/out/filter_validation_20251004.json
       and demo_cache/20251004/responses/simulate.json)
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "model" / "scripts"))
from model import config as cfg

NIGHT = "2025-10-04"
DPI = 200
OUT = cfg.DATA_DIR / "out" / "pitch"
GIF_TRACKS, GIF_FPS, GIF_FRAMES = 40, 10, 80


def gif(sim, contours_ll, out: Path, seed: int = 0) -> None:
    import geopandas as gpd
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from PIL import Image

    from model.simulate import LANDED_OTHER

    landed = np.flatnonzero(sim.status <= LANDED_OTHER)
    pick = np.sort(np.random.default_rng(seed).choice(landed, size=min(GIF_TRACKS, landed.size), replace=False))
    t, tr = sim.times, sim.tracks[pick]
    t0, t1 = float(sim.launch_time[pick].min()), float(sim.end_time[pick].max())
    frames = np.linspace(t0, t1 + 600, GIF_FRAMES)

    lon, lat = tr[:, :, 0], tr[:, :, 1]
    pad = 0.15
    x0, x1 = np.nanmin(lon) - pad, np.nanmax(lon) + pad
    y0, y1 = np.nanmin(lat) - pad, np.nanmax(lat) + pad

    fig, ax = plt.subplots(figsize=(6.4, 5.6), dpi=DPI)
    gpd.read_file(cfg.BORDERS_DIR / "lt_by.geojson").boundary.plot(ax=ax, color="k", lw=0.9, zorder=2)
    gpd.GeoSeries([contours_ll[0.8]]).plot(ax=ax, color="#f4a261", alpha=0.25, edgecolor="none", zorder=1)
    alon, alat = cfg.VILNIUS_AIRPORT
    ang = np.linspace(0, 2 * np.pi, 200)
    rad = cfg.AIRPORT_BUFFER_KM * 1000 / 111320
    ax.plot(alon + rad * np.cos(ang) / np.cos(np.radians(alat)), alat + rad * np.sin(ang),
            color="orange", lw=1.6, zorder=3)
    ax.plot(alon, alat, marker="*", color="orange", markersize=13, markeredgecolor="k", zorder=6)
    ax.text(alon, alat - rad - 0.03, "Vilnius airport\n10 km", fontsize=7, ha="center", va="top", zorder=6)
    for name, (lx, ly) in (("LITHUANIA", (0.27, 0.78)), ("BELARUS", (0.80, 0.06))):
        ax.text(lx, ly, name, transform=ax.transAxes, fontsize=10, color="#555", weight="bold", ha="center")
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect(1 / np.cos(np.radians((y0 + y1) / 2)))
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_xlabel("")
    ax.set_ylabel("")
    lines = [ax.plot([], [], color="#1f3b73", lw=0.9, alpha=0.8, zorder=4)[0] for _ in pick]
    heads = ax.scatter([], [], s=14, color="#1f3b73", edgecolor="w", linewidth=0.4, zorder=5)
    lands = ax.scatter([], [], s=16, marker="x", color="#c0392b", linewidth=1.2, zorder=5)
    clock = ax.text(0.02, 0.97, "", transform=ax.transAxes, fontsize=10, va="top", weight="bold",
                    bbox={"facecolor": "w", "alpha": 0.85, "edgecolor": "none"})
    ax.set_title(f"40 simulated balloons, night of {NIGHT} (ERA5 wind)", fontsize=10)
    ax.plot([], [], color="orange", lw=1.6, label="airport 10 km")
    ax.fill([], [], color="#f4a261", alpha=0.4, label="80% landing zone")
    ax.plot([], [], marker="x", ls="", color="#c0392b", label="landed")
    ax.legend(loc="lower left", fontsize=7, framealpha=0.85)
    fig.tight_layout()

    tz = ZoneInfo(cfg.LOCAL_TZ)
    images, palette = [], None
    for T in frames:
        hx, hy, lx, ly = [], [], [], []
        for j, i in enumerate(pick):
            ok = (t <= T) & np.isfinite(lon[j])
            lines[j].set_data(lon[j, ok], lat[j, ok])
            if not ok.any():
                continue
            if T >= sim.end_time[i]:
                lines[j].set_alpha(0.35)
                lx.append(sim.end_lon[i]), ly.append(sim.end_lat[i])
            else:
                lines[j].set_alpha(0.9)
                k = np.flatnonzero(ok)[-1]
                hx.append(lon[j, k]), hy.append(lat[j, k])
        heads.set_offsets(np.c_[hx, hy] if hx else np.empty((0, 2)))
        lands.set_offsets(np.c_[lx, ly] if lx else np.empty((0, 2)))
        local = datetime.fromtimestamp(T, tz)
        clock.set_text(f"{local:%d %b %H:%M} local   airborne {len(hx)} · landed {len(lx)}")
        fig.canvas.draw()
        im = Image.fromarray(np.asarray(fig.canvas.buffer_rgba())[:, :, :3])
        if palette is None:
            palette = im.quantize(colors=64, method=Image.Quantize.MEDIANCUT)
        images.append(im.quantize(palette=palette, dither=Image.Dither.NONE))
    images += [images[-1]] * GIF_FPS  # hold the last frame 1 s
    images[0].save(out, save_all=True, append_images=images[1:], duration=1000 // GIF_FPS, loop=0, optimize=True)
    plt.close(fig)


def main() -> int:
    from check_backtrack import plot_demo as plot_backtrack
    from check_filter import PRIOR_SEED, TRUTH_SEED
    from check_filter import plot_demo as plot_filter
    from check_post import plot as plot_zones
    from check_radar_track import run_marks

    from model import service
    from model.backtrack import backtrack
    from model.simulate import simulate_raw
    from model.wind import to_epoch

    OUT.mkdir(parents=True, exist_ok=True)
    files = []
    sim, contours, extra, state = service.simulate(NIGHT, cfg.N_DEFAULT, PRIOR_SEED)
    partial = bool(extra["partial"])
    assert not partial, "pitch visuals need the full launch window"

    body = json.loads((ROOT / "demo_cache/20251004/responses/simulate.json").read_text())
    p = OUT / "zones_prior_20251004.png"
    plot_zones(body, state.tracks_sample, p, partial, dpi=DPI)
    files.append(p)

    from model.synthetic_radar import make_synthetic_radar

    v = json.loads((cfg.DATA_DIR / "out" / "radar_track_validation_20251004.json").read_text())
    typ = v["demo"]
    truth_sim = simulate_raw(NIGHT, n=400, seed=TRUTH_SEED, launch_window_local=state.run_key.window_local)
    marks, truth = make_synthetic_radar(sim, k=2, seed=typ["radar_seed"], truth_sim=truth_sim, last_contact=True)
    case = {"steps": run_marks(state, sim, marks, truth), "marks": marks, "truth": truth}
    areas = [round(s["area80"], 2) for s in case["steps"]]
    assert areas == [s["area80"] for s in typ["steps"]], (areas, typ["steps"])
    p = OUT / "filter_typical_20251004.png"
    plot_filter(case, partial, p, dpi=DPI)
    files.append(p)

    lon, lat = typ["truth_landing"]
    bt = backtrack(lon, lat, to_epoch(typ["truth_landing_time"]) + 3600, n=cfg.N_DEFAULT, seed=cfg.SEED_BACKTRACK)
    truth_launch = json.loads((cfg.DATA_DIR / "out" / "backtrack_validation_20251004.json").read_text())["demo"]["true_launch"]
    p = OUT / "backtrack_demo_20251004.png"
    plot_backtrack(bt, tuple(truth_launch) if truth_launch else None, p, partial, dpi=DPI)
    files.append(p)

    p = OUT / "tracks_night_20251004.gif"
    gif(sim, contours, p)
    files.append(p)

    for f in files:
        print(f"{f}  ({f.stat().st_size / 1e6:.2f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
