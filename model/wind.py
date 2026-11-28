"""era5 wind field: 4d interpolation of u, v on (time, height, lat, lon)."""

from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import numpy as np
import xarray as xr
from scipy.interpolate import RegularGridInterpolator

from model import config as cfg

_NAMES = {
    "time": ["valid_time", "time"],
    "level": ["pressure_level", "level", "isobaricInhPa"],
    "lat": ["latitude", "lat"],
    "lon": ["longitude", "lon"],
    "u": ["u", "u_component_of_wind"],
    "v": ["v", "v_component_of_wind"],
    "z": ["z", "geopotential"],
}


def to_epoch(iso: str) -> float:
    """iso string -> unix seconds; naive strings are treated as utc."""
    d = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.timestamp()


def from_epoch(t: float) -> str:
    """unix seconds -> iso utc string."""
    return datetime.fromtimestamp(float(t), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _resolve(ds: xr.Dataset, key: str, required: bool = True) -> str | None:
    names = set(ds.dims) | set(ds.coords) | set(ds.data_vars)
    hit = next((c for c in _NAMES[key] if c in names), None)
    if hit is None and required:
        raise KeyError(f"no {key} in dataset, tried {_NAMES[key]}; have {sorted(names)}")
    return hit


class WindField:
    """u, v (m/s) at arbitrary (t, h, lon, lat); h is geopotential height above msl (m)."""

    def __init__(self, files: list[Path]):
        if not files:
            raise FileNotFoundError(f"no era5_pl_*.nc in {cfg.ERA5_DIR}")
        parts = []
        for f in files:
            ds = xr.open_dataset(f)
            n = {k: _resolve(ds, k, required=(k != "z")) for k in _NAMES}
            keep = [n["u"], n["v"]] + ([n["z"]] if n["z"] else [])
            ds = ds[keep].rename({n[k]: k for k in ("time", "level", "lat", "lon", "u", "v")}
                                 | ({n["z"]: "z"} if n["z"] else {}))
            # drop scalar/aux coords (number, expver) that break concat
            ds = ds.drop_vars([c for c in ds.coords if c not in ("time", "level", "lat", "lon")])
            parts.append(ds.load())
        ds = xr.concat(parts, dim="time").sortby("time")
        _, uniq = np.unique(ds["time"].values, return_index=True)
        ds = ds.isel(time=uniq)  # drop duplicate hours if files overlap
        ds = ds.sortby("lat")  # ascending latitude
        # order levels so height increases: high pressure first (925 -> 400)
        ds = ds.sortby("level", ascending=False)
        ds = ds.transpose("time", "level", "lat", "lon")

        self.files = [Path(f) for f in files]
        self.levels_hpa = ds["level"].values.astype(float)
        self.lat = ds["lat"].values.astype(float)
        self.lon = ds["lon"].values.astype(float)
        self.t = ds["time"].values.astype("datetime64[s]").astype("int64").astype(float)
        self.t_min, self.t_max = float(self.t[0]), float(self.t[-1])
        self.lon_range = (float(self.lon[0]), float(self.lon[-1]))
        self.lat_range = (float(self.lat[0]), float(self.lat[-1]))

        u = ds["u"].values.astype(np.float64)
        v = ds["v"].values.astype(np.float64)
        if "z" in ds:
            h = ds["z"].values.astype(np.float64) / cfg.G0
            self.height_source = "geopotential"
        else:  # assumption: fixed standard-atmosphere heights
            fb = np.array([cfg.FALLBACK_LEVEL_HEIGHT_M[int(p)] for p in self.levels_hpa], float)
            h = np.broadcast_to(fb[None, :, None, None], u.shape).copy()
            self.height_source = "fallback"
        if np.isnan(u).any() or np.isnan(v).any() or np.isnan(h).any():
            raise ValueError("NaNs in era5 wind/height data")
        self.u_grid, self.v_grid, self.h_grid = u, v, h

        self.n_levels = len(self.levels_hpa)
        lev_idx = np.arange(self.n_levels, dtype=float)
        axes = (self.t, lev_idx, self.lat, self.lon)
        kw = dict(method="linear", bounds_error=False, fill_value=None)
        self.interp_u = RegularGridInterpolator(axes, u, **kw)
        self.interp_v = RegularGridInterpolator(axes, v, **kw)
        self.interp_h = RegularGridInterpolator(axes, h, **kw)
        # same grid, (u, v, h) stacked as trailing dim: one corner lookup instead of three
        self._interp_uvh = RegularGridInterpolator(axes, np.stack([u, v, h], axis=-1), **kw)
        self.last_n_clipped = 0

    def __repr__(self) -> str:
        return (f"WindField(t={from_epoch(self.t_min)}..{from_epoch(self.t_max)} [{self.t.size}], "
                f"levels={self.levels_hpa.astype(int).tolist()}, lat={self.lat_range}, "
                f"lon={self.lon_range}, grid={self.lat.size}x{self.lon.size}, h={self.height_source})")

    def _check_inputs(self, t, lon, lat):
        t = np.asarray(t, dtype=float).ravel()
        lon = np.asarray(lon, dtype=float).ravel()
        lat = np.asarray(lat, dtype=float).ravel()
        bad = (t < self.t_min) | (t > self.t_max) | ~np.isfinite(t)
        if bad.any():
            i = int(np.argmax(bad))
            raise ValueError(
                f"{int(bad.sum())} time value(s) outside era5 range "
                f"{from_epoch(self.t_min)}..{from_epoch(self.t_max)}, "
                f"e.g. t={t[i]} ({from_epoch(t[i]) if np.isfinite(t[i]) else t[i]})"
            )
        lon_c = np.clip(lon, *self.lon_range)
        lat_c = np.clip(lat, *self.lat_range)
        self.last_n_clipped = int(((lon_c != lon) | (lat_c != lat)).sum())
        return t, lon_c, lat_c

    def levels_at(self, t, lon, lat) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """u, v, h at every pressure level for each particle -> three [n, n_levels] arrays."""
        t, lon, lat = self._check_inputs(t, lon, lat)
        n, nl = t.size, self.n_levels
        pts = np.empty((n, nl, 4))
        pts[..., 0] = t[:, None]
        pts[..., 1] = np.arange(nl)[None, :]
        pts[..., 2] = lat[:, None]
        pts[..., 3] = lon[:, None]
        uvh = self._interp_uvh(pts.reshape(-1, 4)).reshape(n, nl, 3)
        return uvh[..., 0], uvh[..., 1], uvh[..., 2]

    def uv(self, t, h, lon, lat) -> tuple[np.ndarray, np.ndarray]:
        """wind (u east, v north) in m/s at unix time t, height h (m), lon, lat; arrays of shape [n]."""
        h = np.asarray(h, dtype=float).ravel()
        U, V, H = self.levels_at(t, lon, lat)  # [n, L]
        n, nl = H.shape
        # index of the first level above h, then clamp to a valid bracketing pair
        k = (H < h[:, None]).sum(axis=1)
        k = np.clip(k, 1, nl - 1)
        rows = np.arange(n)
        h0, h1 = H[rows, k - 1], H[rows, k]
        # clamp weight: below lowest -> lowest level, above highest -> highest level
        w = np.clip((h - h0) / (h1 - h0), 0.0, 1.0)
        u = U[rows, k - 1] + w * (U[rows, k] - U[rows, k - 1])
        v = V[rows, k - 1] + w * (V[rows, k] - V[rows, k - 1])
        return u, v


@lru_cache(maxsize=1)
def get_wind_field() -> WindField:
    """load all cached era5 files once per process."""
    return WindField(sorted(cfg.ERA5_DIR.glob("era5_pl_*.nc")))
