"""inspect an era5 netcdf file: structure, ranges, and a vilnius airport profile.

usage: python model/scripts/inspect_era5.py data/era5/era5_pl_20251004.nc
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import xarray as xr

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from model import config as cfg  # noqa: E402

PROBE_TIME = "2025-10-04T18:00"


def find_name(ds: xr.Dataset, candidates: list[str]) -> str | None:
    names = set(ds.dims) | set(ds.coords) | set(ds.data_vars)
    return next((c for c in candidates if c in names), None)


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    path = Path(sys.argv[1])
    ds = xr.open_dataset(path)
    print(f"file: {path} ({path.stat().st_size / 1e6:.2f} MB)\n")
    print("dims:", dict(ds.sizes))
    print("coords:", list(ds.coords))
    print("data_vars:", list(ds.data_vars))
    print("\nunits:")
    for n in list(ds.data_vars) + list(ds.coords):
        a = ds[n].attrs
        print(f"  {n}: units={a.get('units', '-')!r} long_name={a.get('long_name', '-')!r}")

    t = find_name(ds, ["valid_time", "time"])
    lev = find_name(ds, ["pressure_level", "level", "isobaricInhPa"])
    lat = find_name(ds, ["latitude", "lat"])
    lon = find_name(ds, ["longitude", "lon"])
    u = find_name(ds, ["u", "u_component_of_wind"])
    v = find_name(ds, ["v", "v_component_of_wind"])
    z = find_name(ds, ["z", "geopotential"])
    print(f"\nresolved names: time={t} level={lev} lat={lat} lon={lon} u={u} v={v} z={z}")

    if t:
        tv = ds[t].values
        print(f"time: {tv.min()} .. {tv.max()} ({tv.size} steps)")
    if lev:
        print("levels:", ds[lev].values.tolist())
    if lat:
        la = ds[lat].values
        desc = la.size > 1 and la[0] > la[-1]
        print(f"lat: {la.min()} .. {la.max()} ({la.size}), descending={desc}")
    if lon:
        lo = ds[lon].values
        print(f"lon: {lo.min()} .. {lo.max()} ({lo.size})")

    print("\nnan check:")
    for n in ds.data_vars:
        if np.issubdtype(ds[n].dtype, np.number):
            k = int(ds[n].isnull().sum())
            print(f"  {n}: {k} NaN of {ds[n].size}" + ("  <-- FLAG" if k else ""))

    if not all([t, lev, lat, lon, u, v]):
        print("\nmissing required names, skip probe")
        return 1

    alon, alat = cfg.VILNIUS_AIRPORT
    try:
        pt = ds.sel({lat: alat, lon: alon}, method="nearest").sel({t: np.datetime64(PROBE_TIME)})
    except KeyError:
        print(f"\n{PROBE_TIME} not in file, skip probe")
        return 0
    print(f"\nnearest grid point to vilnius airport ({alon}, {alat}): "
          f"lon={float(pt[lon]):.2f} lat={float(pt[lat]):.2f} at {PROBE_TIME}Z")
    print(f"  {'hPa':>5} {'u m/s':>8} {'v m/s':>8} {'spd m/s':>8} {'h m':>8}")
    for p in ds[lev].values:
        row = pt.sel({lev: p})
        uu, vv = float(row[u]), float(row[v])
        h = float(row[z]) / cfg.G0 if z else float("nan")
        print(f"  {int(p):>5} {uu:8.2f} {vv:8.2f} {np.hypot(uu, vv):8.2f} {h:8.0f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
