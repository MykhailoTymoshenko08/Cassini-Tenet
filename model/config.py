"""ml module config. values come from config/params.yaml (single source of truth);
this module only exposes them as UPPER_CASE constants for the drift model."""

from __future__ import annotations

import sys
from pathlib import Path

# --- paths (relative to repo root) ---
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.config import load_params  # noqa: E402

_P = load_params()
_B = _P["balloon"]
_E = _P["era5"]

DATA_DIR = REPO_ROOT / _P["paths"]["data"]
ERA5_DIR = REPO_ROOT / _P["paths"]["era5"]
BORDERS_DIR = REPO_ROOT / _P["paths"]["borders"]
PLOTS_DIR = REPO_ROOT / _P["paths"]["plots"]

# --- region ---
LON_MIN, LON_MAX = _P["aoi"]["lon_min"], _P["aoi"]["lon_max"]
LAT_MIN, LAT_MAX = _P["aoi"]["lat_min"], _P["aoi"]["lat_max"]
REGION = {"lon": (LON_MIN, LON_MAX), "lat": (LAT_MIN, LAT_MAX)}
CDS_AREA = list(_E["area_nwse"])  # cds order: [N, W, S, E]

# --- era5 ---
ERA5_DATASET = _E["pressure_levels_dataset"]
DATES = list(_E["dates"])
HOURS = [f"{h:02d}:00" for h in range(24)]  # all 24 hours utc
PRESSURE_LEVELS = list(_E["levels_hpa"])  # hPa
ERA5_VARIABLES = list(_E["pressure_variables"])
# assumption: standard-atmosphere level heights, used only if geopotential is missing
FALLBACK_LEVEL_HEIGHT_M = {int(k): v for k, v in _E["fallback_level_height_m"].items()}
G0 = 9.80665  # m/s^2, geopotential -> geopotential height

# --- geography ---
VILNIUS_AIRPORT = (_P["airport"]["lon"], _P["airport"]["lat"])  # lon, lat
AIRPORT_BUFFER_KM = _P["airport"]["buffer_km"]  # assumption: risk radius around the airport
AREA_CRS = _P["crs"]["metric"]  # lks-94, metric work (areas, distances)

# --- balloon physics (all assumptions, see params.yaml [A]) ---
W_UP_MEAN = _B["ascent_rate_ms"]["mean"]  # m/s
W_UP_STD = _B["ascent_rate_ms"]["std"]  # m/s
W_UP_MIN, W_UP_MAX = _B["ascent_rate_ms"]["clip"]  # m/s
CRUISE_ALT_KM = _B["cruise_alt_km"]  # mixture used by the api mock, not by model/simulate.py
H_FLOAT_MIN, H_FLOAT_MAX = _B["float_alt_m"]  # m, uniform float altitude
W_DOWN_MIN, W_DOWN_MAX = _B["flight"]["descent_rate_ms"]  # m/s
FLIGHT_DURATION_H = tuple(_B["flight"]["duration_h"])  # api mock prior
T_FLOAT_MEDIAN_S = _B["flight"]["float_time_s"]["median_s"]  # lognormal median, calibrated
T_FLOAT_SIGMA = _B["flight"]["float_time_s"]["sigma"]  # lognormal sigma (log space)
MAX_FLIGHT_S = _B["flight"]["max_flight_s"]  # hard stop per particle
WIND_NOISE_STD = _B["wind_noise"]["sigma_ms"]  # m/s
WIND_NOISE_TAU_S = _B["wind_noise"]["corr_h"] * 3600  # s, ar(1) correlation time
DT_S = _B["dt_s"]  # s, integration step
TRACK_STRIDE = int(_B.get("track_stride", 1))  # store every k-th step in tracks
N_DEFAULT = int(_B["n_runs_ui"])  # default lt particles per /simulate
SEED_SIMULATE = int(_B["default_seeds"]["simulate"])  # api default seed (real/cached), pitch prior
SEED_BACKTRACK = int(_B["default_seeds"]["backtrack"])  # api default seed (real/cached), pitch backtrack
MAX_HORIZONTAL_SPEED_MS = _B["sanity"]["max_horizontal_speed_ms"]

# --- launch prior ---
LAUNCH_LOCAL_START, LAUNCH_LOCAL_END = _B["launch"]["time_local"]
LOCAL_TZ = _P["timezone"]
LAUNCH_DIST_KM = _B["launch"]["dist_km"]  # mixture used by the api mock
LAUNCH_BUFFER_KM = _B["launch"]["buffer_km"]  # belarus-side band along the border segment
LAUNCH_SEGMENT_BBOX = {k: tuple(v) for k, v in _B["launch"]["segment_bbox"].items()}  # lon/lat ranges
