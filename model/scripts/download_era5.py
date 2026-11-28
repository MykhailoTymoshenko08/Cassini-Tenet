"""download era5 pressure-level wind, one cds request per day, submitted in parallel.

usage: python model/scripts/download_era5.py [--day YYYY-MM-DD]
credentials: ~/.cdsapirc (url https://cds.climate.copernicus.eu/api)
"""

from __future__ import annotations

import argparse
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import cdsapi

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from model import config as cfg  # noqa: E402

POLL_S = 30
CDS_URL = "https://cds.climate.copernicus.eu/api"


def log(day: str, msg: str) -> None:
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] [{day}] {msg}", flush=True)


def out_path(day: str) -> Path:
    return cfg.ERA5_DIR / f"era5_pl_{day.replace('-', '')}.nc"


def build_request(day: str) -> dict:
    y, m, d = day.split("-")
    return {
        "product_type": ["reanalysis"],
        "variable": cfg.ERA5_VARIABLES,
        "year": [y],
        "month": [m],
        "day": [d],
        "time": cfg.HOURS,
        "pressure_level": [str(p) for p in cfg.PRESSURE_LEVELS],
        "data_format": "netcdf",
        "download_format": "unzipped",
        "area": cfg.CDS_AREA,
    }


def fetch_day(day: str, resume_id: str | None = None) -> tuple[str, bool, str]:
    target = out_path(day)
    if target.exists() and target.stat().st_size > 0:
        log(day, f"skip, exists ({target.stat().st_size / 1e6:.2f} MB)")
        return day, True, "skipped"
    try:
        # one client per thread; key comes from ~/.cdsapirc
        client = cdsapi.Client(url=CDS_URL, wait_until_complete=False, quiet=True)
        if resume_id:  # attach to an already queued job instead of submitting a new one
            remote = client.client.get_remote(resume_id)
            log(day, f"resumed, request_id={remote.request_id}")
        else:
            remote = client.retrieve(cfg.ERA5_DATASET, build_request(day))
            log(day, f"submitted, request_id={remote.request_id}")
        last = None
        while True:
            state = remote.status
            if state != last:
                log(day, f"state -> {state}")
                last = state
            if state == "successful":
                break
            if state not in ("accepted", "running"):
                remote.results_ready  # raises with the server error message
                raise RuntimeError(f"unexpected state {state!r}")
            time.sleep(POLL_S)
        tmp = target.with_suffix(".nc.part")
        remote.download(str(tmp))
        tmp.rename(target)
        log(day, f"done -> {target} ({target.stat().st_size / 1e6:.2f} MB)")
        return day, True, "ok"
    except Exception as e:  # noqa: BLE001
        log(day, "FAILED:\n" + "".join(traceback.format_exception(e)))
        text = str(e).lower()
        if "queued requests" in text:
            log(day, "hint: cds queue limit hit; an earlier job is still queued, "
                     "resume it with --day DAY --resume REQUEST_ID")
        if "licen" in text or "403" in text or "forbidden" in text:
            log(day, "hint: accept the ERA5 licence on the dataset page "
                     "(https://cds.climate.copernicus.eu/datasets/reanalysis-era5-pressure-levels"
                     "?tab=download#manage-licences)")
        return day, False, repr(e)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", help="fetch a single day, YYYY-MM-DD")
    ap.add_argument("--resume", metavar="REQUEST_ID", help="with --day: poll/download an existing cds job")
    args = ap.parse_args()
    if args.resume and not args.day:
        ap.error("--resume needs --day")

    days = [args.day] if args.day else list(cfg.DATES)
    # key night first so its request enters the queue first
    if "2025-10-04" in days:
        days.remove("2025-10-04")
        days.insert(0, "2025-10-04")
    cfg.ERA5_DIR.mkdir(parents=True, exist_ok=True)

    results = {}
    with ThreadPoolExecutor(max_workers=len(days)) as pool:
        futs = []
        for day in days:
            futs.append(pool.submit(fetch_day, day, args.resume))
            time.sleep(1)  # keep submission order
        for f in as_completed(futs):
            day, ok, info = f.result()
            results[day] = (ok, info)

    print("\nsummary:", flush=True)
    for day in sorted(results):
        ok, info = results[day]
        print(f"  {day}: {'OK' if ok else 'FAIL'} {info}", flush=True)
    return 0 if all(ok for ok, _ in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
