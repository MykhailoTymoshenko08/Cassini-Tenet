"""fallback era5 source: ARCO-ERA5 public zarr on GCS (anonymous), same output as the CDS files.

usage: python model/scripts/download_era5_arco.py --day 2025-10-05 [--end-hour 9] [--check-time 2025-10-04T23:00]
note: each zarr chunk is one hour x 37 levels x the globe (~100 MB), so a day is ~5-7 GB transfer.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import xarray as xr

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from model import config as cfg  # noqa: E402

STORE = "gs://gcp-public-data-arco-era5/ar/full_37-1h-0p25deg-chunk-1.zarr-v3"
SOURCE = "ARCO-ERA5 (GCS)"
VARS = {"u_component_of_wind": "u", "v_component_of_wind": "v", "geopotential": "z"}
WORKERS = 6


def log(msg: str) -> None:
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def open_store() -> xr.Dataset:
    return xr.open_zarr(STORE, storage_options={"token": "anon"}, chunks=None)


def _region(ds: xr.Dataset) -> dict:
    """index selectors: our levels, descending lat (as stored), lon in 0-360."""
    lon0, lon1 = cfg.LON_MIN % 360, cfg.LON_MAX % 360
    if lon0 > lon1:
        raise ValueError("region crosses 0 deg longitude; not supported")
    return dict(level=list(cfg.PRESSURE_LEVELS), latitude=slice(cfg.LAT_MAX, cfg.LAT_MIN),
                longitude=slice(lon0, lon1))


def fetch(ds: xr.Dataset, times: np.ndarray) -> xr.Dataset:
    """load u, v, z for `times` over the region, one (hour, variable) chunk per task."""
    sel = _region(ds)
    tasks = [(t, v) for t in times for v in VARS]
    parts: dict[tuple, xr.DataArray] = {}
    t0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futs = {pool.submit(lambda t, v: ds[v].sel(time=t).sel(**sel).load(), t, v): (t, v) for t, v in tasks}
        for k, f in enumerate(as_completed(futs), 1):
            parts[futs[f]] = f.result()
            if k % 6 == 0 or k == len(tasks):
                el = time.perf_counter() - t0
                log(f"  {k}/{len(tasks)} chunks ({el:.0f} s, ~{el / k * (len(tasks) - k):.0f} s left)")
    out = {}
    for v, short in VARS.items():
        da = xr.concat([parts[(t, v)] for t in times], dim="time")
        out[short] = da
    return xr.Dataset(out)


def to_cds_layout(ds: xr.Dataset) -> xr.Dataset:
    """same dims / names / units as the new-CDS netcdf: valid_time, pressure_level, latitude, longitude; u, v, z."""
    ds = ds.rename({"time": "valid_time", "level": "pressure_level"})
    ds = ds.assign_coords(longitude=((ds.longitude + 180) % 360) - 180)
    ds["pressure_level"] = ds["pressure_level"].astype("float64")
    ds["pressure_level"].attrs.update(units="hPa", long_name="pressure")
    ds["latitude"].attrs.update(units="degrees_north", long_name="latitude")
    ds["longitude"].attrs.update(units="degrees_east", long_name="longitude")
    ds["u"].attrs.update(units="m s**-1", long_name="U component of wind")
    ds["v"].attrs.update(units="m s**-1", long_name="V component of wind")
    ds["z"].attrs.update(units="m**2 s**-2", long_name="Geopotential")
    ds.attrs.update(source=SOURCE, store=STORE)
    return ds.transpose("valid_time", "pressure_level", "latitude", "longitude")


def sanity(ds_arco: xr.Dataset, check_time: str) -> dict:
    """compare one hour against our CDS file at the same grid points."""
    day = check_time[:10].replace("-", "")
    cds_path = cfg.ERA5_DIR / f"era5_pl_{day}.nc"
    if not cds_path.exists():
        raise FileNotFoundError(f"no CDS file for the sanity hour: {cds_path}")
    t = np.datetime64(check_time)
    a = to_cds_layout(fetch(ds_arco, np.array([t])))
    c = xr.open_dataset(cds_path).sel(valid_time=t)
    a = a.sel(valid_time=t)
    res = {}
    for v in ("u", "v", "z"):
        av = a[v].sel(pressure_level=c.pressure_level, latitude=c.latitude, longitude=c.longitude, method="nearest")
        d = np.abs(av.values - c[v].values)
        res[v] = float(np.nanmax(d))
    res["grid_match"] = bool(np.allclose(a.latitude.values, c.latitude.values)
                             and np.allclose(a.longitude.values, c.longitude.values))
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", required=True)
    ap.add_argument("--check-time", default="2025-10-04T23:00")
    ap.add_argument("--end-hour", type=int, default=23, help="last utc hour to fetch (partial day if < 23)")
    args = ap.parse_args()

    target = cfg.ERA5_DIR / f"era5_pl_{args.day.replace('-', '')}.nc"
    if target.exists() and target.stat().st_size > 0:
        log(f"skip: {target} already exists (CDS won the race?)")
        return 0
    log(f"opening {STORE} (anonymous)")
    ds = open_store()
    stop = ds.attrs.get("valid_time_stop")
    log(f"valid_time_stop={stop} valid_time_stop_era5t={ds.attrs.get('valid_time_stop_era5t')}")
    if stop and args.day > stop:
        log(f"STOP: {args.day} is after valid_time_stop {stop}")
        return 2

    log(f"sanity: {args.check_time} ARCO vs CDS file")
    s = sanity(ds, args.check_time)
    log(f"sanity max |diff|: u={s['u']:.4g} m/s v={s['v']:.4g} m/s z={s['z']:.4g} m2/s2 grid_match={s['grid_match']}")
    if not (s["grid_match"] and s["u"] < 0.05 and s["v"] < 0.05 and s["z"] < 5.0):
        log("STOP: ARCO and CDS disagree; not writing the day file")
        return 3

    end = f"{args.day}T{args.end_hour:02d}:00"
    times = np.arange(np.datetime64(f"{args.day}T00:00"), np.datetime64(end) + 1, np.timedelta64(1, "h"))
    log(f"fetching {args.day}: {len(times)} h x {len(VARS)} vars, levels {cfg.PRESSURE_LEVELS}")
    out = to_cds_layout(fetch(ds, times))
    bad = int(sum(int(out[v].isnull().sum()) for v in ("u", "v", "z")))
    if bad:
        log(f"STOP: {bad} NaN values in the subset")
        return 4

    if target.exists() and target.stat().st_size > 0:
        log(f"skip write: {target} appeared meanwhile (CDS won the race)")
        return 0
    tmp = target.with_suffix(".nc.arco-part")
    out.to_netcdf(tmp)
    tmp.rename(target)  # atomic on the same filesystem: the watcher only ever sees a complete file
    sidecar = target.with_suffix(".source.json")
    sidecar.write_text(json.dumps({
        "file": target.name, "source": SOURCE, "store": STORE, "day": args.day,
        "levels_hpa": cfg.PRESSURE_LEVELS, "area_nwse": cfg.CDS_AREA,
        "hours_utc": [str(times[0])[11:16], str(times[-1])[11:16]], "partial_day": bool(args.end_hour < 23),
        "sanity_vs_cds": {"time": args.check_time, **s},
        "written_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }, indent=1))
    log(f"done -> {target} ({target.stat().st_size / 1e6:.2f} MB), sidecar {sidecar.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
