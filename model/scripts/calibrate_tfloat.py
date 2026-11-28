"""float-time sensitivity table (no auto-pick; the prior lives in params.yaml).

usage: python model/scripts/calibrate_tfloat.py [--date 2025-10-04] [--n 1000] [--sigma 0.8]
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from model import config as cfg  # noqa: E402
from model.simulate import (  # noqa: E402
    OUT_OF_TIME, PARTIAL_LABEL, PARTIAL_WINDOW_LOCAL, border_distance_km,
    needs_partial_window, simulate_raw,
)
from model.wind import from_epoch, get_wind_field  # noqa: E402

MEDIANS_S = [0, 600, 1200, 1800, 3600, 7200, 10800]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default="2025-10-04")
    ap.add_argument("--n", type=int, default=1000)
    ap.add_argument("--sigma", type=float, default=cfg.T_FLOAT_SIGMA)
    args = ap.parse_args()

    wf = get_wind_field()
    print(f"wind: {from_epoch(wf.t_min)} .. {from_epoch(wf.t_max)} ({len(wf.files)} file(s))")
    window = PARTIAL_WINDOW_LOCAL if needs_partial_window(args.date, wf) else None
    if window:
        print(f"*** {PARTIAL_LABEL} (launch {window[0]}-{window[1]} local) ***")
    print(f"date={args.date} n_lt={args.n} (conditioned) sigma={args.sigma} "
          f"prior in params.yaml: median={cfg.T_FLOAT_MEDIAN_S} s sigma={cfg.T_FLOAT_SIGMA}\n")
    hdr = (f"{'median_s':>8} {'%viable':>8} {'d_p10':>6} {'d_p50':>6} {'d_p90':>6} "
           f"{'%air10':>7} {'%oot':>6} {'time_s':>7}")
    print(hdr)
    print("-" * len(hdr))
    for med in MEDIANS_S:
        t0 = time.perf_counter()
        r = simulate_raw(args.date, n=args.n, seed=42, t_float_median_s=med, t_float_sigma=args.sigma,
                         store_tracks=False, launch_window_local=window, conditioned=True)
        d = border_distance_km(r.end_lon, r.end_lat)  # all kept particles landed in lt
        p10, p50, p90 = np.percentile(d, [10, 50, 90]) if d.size else (np.nan,) * 3
        viable = 100 * r.meta["viability"]
        air = 100 * (r.min_airport_km <= cfg.AIRPORT_BUFFER_KM).mean() if r.n else np.nan
        oot = 100 * (r.meta["all_status"] == OUT_OF_TIME).mean()
        mark = " <- prior" if med == cfg.T_FLOAT_MEDIAN_S else ""
        short = f"  (only {r.n} lt)" if r.meta["shortfall"] else ""
        print(f"{med:>8} {viable:8.1f} {p10:6.1f} {p50:6.1f} {p90:6.1f} {air:7.1f} {oot:6.1f} "
              f"{time.perf_counter() - t0:7.1f}{mark}{short}")
    print("\n%viable = lt landings / all launched; d = lt landing distance from border (km); "
          "%air10 = lt tracks within 10 km of the airport; %oot = out_of_time of all launched")
    return 0


if __name__ == "__main__":
    sys.exit(main())
