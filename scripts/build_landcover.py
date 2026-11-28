"""Build offline land cover from public CLC2018 mirrors.

Run ``uv run python scripts/build_landcover.py``. Raw data and service metadata
are cached under data/landcover/raw. No account or credentials are used. To use
an already downloaded GeoTIFF, pass ``--raw /path/to/source.tif``. A source with
ordinal CLC values 1..44 are decoded using the documented CLC nomenclature;
three-digit CLC values are used directly. Never infer classes from RGB colors.

Default order: checksum-verified Zenodo raster, then AquaINFRA HTTP COG AOI window.
The EEA datastore and ArcGIS ImageServer remain available as explicit source options.
Export parameters follow https://developers.arcgis.com/rest/services-reference/
enterprise/export-image/ (TIFF, nearest neighbour, no rendering function).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import time
import zipfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlparse
from urllib.request import urlopen

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.features import geometry_mask
from rasterio.shutil import copy as raster_copy
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject, transform_bounds
from rasterio.windows import Window
from rasterio.windows import from_bounds as window_from_bounds
from shapely.geometry import box
from shapely.ops import transform

from core.config import ROOT, load_params
from core.landcover import CLASSES, DATASETS, dataset_attribution, png, reclassify


class LoginRequired(RuntimeError):
    pass


def fetch(url: str, path: Path) -> Path:
    if path.exists():
        print(f"Cache: {path}", flush=True)
        return path
    print(f"Download: {url}", flush=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(path.suffix + ".part")
    try:
        with urlopen(url, timeout=30) as response:
            target = response.url.lower()
            if any(word in target for word in ("login", "authenticate", "signin")):
                raise LoginRequired("Source requires login; stop and ask the operator")
            with partial.open("wb") as dst:
                shutil.copyfileobj(response, dst)
        partial.replace(path)
        path.with_suffix(path.suffix + ".url").write_text(url + "\n")
    finally:
        partial.unlink(missing_ok=True)
    return path


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links.extend(v for k, v in attrs if k == "href" and v)


def zenodo_source(cache: Path, cfg: dict) -> Path:
    source = cfg["zenodo"]
    path = fetch(source["url"], cache / Path(urlparse(source["url"]).path).name)
    with path.open("rb") as src:
        actual = hashlib.file_digest(src, "sha256").hexdigest()
    if actual != source["sha256"]:
        raise ValueError(f"Zenodo SHA256 mismatch: {actual}")
    print(f"Verified SHA256: {actual}", flush=True)
    return path


def aquainfra_source(cache: Path, cfg: dict, bounds_ll: tuple) -> Path:
    """Read native pixels only for the AOI through GDAL HTTP range requests."""
    url = cfg["aquainfra_url"]
    digest = hashlib.sha256((url + repr(bounds_ll)).encode()).hexdigest()[:12]
    path = cache / f"aquainfra_aoi_{digest}.tif"
    if path.exists():
        print(f"Cache: {path}", flush=True)
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".part.tif")
    try:
        with (
            rasterio.Env(
                GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
                GDAL_HTTP_TIMEOUT=30,
                CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
            ),
            rasterio.open(url) as src,
        ):
            if src.count != 1 or not src.crs:
                raise ValueError("AquaINFRA source is not a native classification raster")
            bounds = transform_bounds(4326, src.crs, *bounds_ll, densify_pts=101)
            raw_window = window_from_bounds(*bounds, transform=src.transform)
            left, top = math.floor(raw_window.col_off), math.floor(raw_window.row_off)
            right = math.ceil(raw_window.col_off + raw_window.width)
            bottom = math.ceil(raw_window.row_off + raw_window.height)
            window = Window(left, top, right - left, bottom - top).intersection(
                Window(0, 0, src.width, src.height)
            )
            profile = {
                "driver": "GTiff",
                "width": int(window.width),
                "height": int(window.height),
                "count": 1,
                "dtype": src.dtypes[0],
                "crs": src.crs,
                "transform": src.window_transform(window),
                "nodata": src.nodata,
                "compress": "DEFLATE",
                "tiled": True,
            }
            with rasterio.open(partial, "w", **profile) as dst:
                dst.write(src.read(1, window=window), 1)
                dst.update_tags(source_url=url)
        partial.replace(path)
        path.with_suffix(".tif.url").write_text(url + "\n")
    finally:
        partial.unlink(missing_ok=True)
    return path


def directory_source(cache: Path, cfg: dict) -> Path:
    url = cfg["download_directory"]
    index = fetch(url, cache / "directory.html")
    parser = Links()
    parser.feed(index.read_text())
    links = [urljoin(url, href) for href in parser.links]
    files = [
        link for link in links if urlparse(link).path.lower().endswith((".tif", ".tiff", ".zip"))
    ]
    if not files:
        raise RuntimeError("No GeoTIFF or ZIP links in EEA directory listing")
    # Prefer the native raster over an archive when both are listed.
    files.sort(key=lambda u: (u.lower().endswith(".zip"), u))
    downloaded = fetch(files[0], cache / Path(urlparse(files[0]).path).name)
    if downloaded.suffix.lower() != ".zip":
        return downloaded
    with zipfile.ZipFile(downloaded) as archive:
        rasters = [name for name in archive.namelist() if name.lower().endswith((".tif", ".tiff"))]
        if len(rasters) != 1:
            raise RuntimeError(f"Expected one raster in archive, found {len(rasters)}")
        target = cache / Path(rasters[0]).name
        if not target.exists():
            with archive.open(rasters[0]) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
        return target


def image_source(cache: Path, cfg: dict, bounds: tuple) -> Path:
    service = cfg["image_service"]
    metadata = json.loads(fetch(service + "?f=pjson", cache / "image_service.json").read_text())
    if "error" in metadata:
        raise RuntimeError(f"ImageServer metadata error: {metadata['error']}")
    resolution = cfg["resolution_m"]
    width = math.ceil((bounds[2] - bounds[0]) / resolution)
    height = math.ceil((bounds[3] - bounds[1]) / resolution)
    if width > metadata.get("maxImageWidth", 4096) or height > metadata.get("maxImageHeight", 4096):
        raise RuntimeError("AOI exceeds ImageServer export limits; use the directory download")
    params = {
        "f": "image",
        "bbox": ",".join(map(str, bounds)),
        "bboxSR": 3035,
        "imageSR": 3035,
        "size": f"{width},{height}",
        "format": "tiff",
        "pixelType": "U16",
        "interpolation": "RSP_NearestNeighbor",
        "renderingRule": json.dumps({"rasterFunction": "None"}),
        "adjustAspectRatio": "false",
    }
    url = service + "/exportImage?" + urlencode(params)
    digest = hashlib.sha256(url.encode()).hexdigest()[:12]
    path = fetch(url, cache / f"image_aoi_{digest}.tif")
    # ArcGIS can return an error JSON with HTTP 200, or a default RGB renderer.
    with rasterio.open(path) as src:
        if src.count != 1:
            raise RuntimeError("ImageServer returned rendered colors, not native land-cover values")
    return path


def build(raw: Path, output: Path, *, source_dataset="CLC2018", encoding="auto") -> dict:
    cfg = load_params()["landcover"]
    aoi = load_params()["aoi"]
    bounds_ll = (aoi["lon_min"], aoi["lat_min"], aoi["lon_max"], aoi["lat_max"])
    bounds = transform_bounds(4326, 3035, *bounds_ll, densify_pts=101)
    resolution = (
        cfg["worldcover_resolution_m"]
        if source_dataset == "ESA_WorldCover_2021"
        else cfg["resolution_m"]
    )
    left, bottom = (math.floor(v / resolution) * resolution for v in bounds[:2])
    right, top = (math.ceil(v / resolution) * resolution for v in bounds[2:])
    affine = from_origin(left, top, resolution, resolution)
    height, width = round((top - bottom) / resolution), round((right - left) / resolution)
    native = np.zeros((height, width), dtype=np.uint16)
    with rasterio.open(raw) as src:
        if src.count != 1 or not src.crs:
            raise ValueError("Expected a georeferenced single-band classification raster")
        reproject(
            rasterio.band(src, 1),
            native,
            src_transform=src.transform,
            src_crs=src.crs,
            src_nodata=src.nodata,
            dst_transform=affine,
            dst_crs="EPSG:3035",
            dst_nodata=0,
            resampling=Resampling.nearest,
        )
    values = np.unique(native[native > 0])
    if source_dataset.startswith("CLC2018"):
        if encoding == "ordinal" or (encoding == "auto" and values.size and values.max() <= 50):
            print("Encoding: ordinal CLC 1..44; decoding to three-digit codes", flush=True)
            codes = sorted({c for item in cfg["classes"].values() for c in item["clc_codes"]})
            table = np.zeros(65536, dtype=np.uint16)
            table[1:45] = codes
            native = table[native]
        elif values.size and values.max() <= 50:
            raise ValueError(
                "CLC raster uses ordinal codes; verify its attribute table and use --encoding ordinal"
            )
        else:
            print(f"Encoding: three-digit CLC; values {values.tolist()}", flush=True)
    classified = reclassify(native, source_dataset)
    to_grid = Transformer.from_crs(4326, 3035, always_xy=True)
    # Densify geographic edges before projection so the rectangular AOI is clipped accurately.
    region = transform(to_grid.transform, box(*bounds_ll).segmentize(0.01))
    classified[~geometry_mask([region], (height, width), affine, invert=True)] = 0
    if not (classified > 0).any():
        raise ValueError("Source raster contains no data in the AOI")
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".working.tif")
    partial = output.with_suffix(".part.tif")
    attribution = (
        cfg["attribution"]
        if source_dataset.startswith("CLC2018")
        else "© ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021)"
    )
    attribution = dataset_attribution(source_dataset, attribution)
    try:
        with rasterio.open(
            temporary,
            "w",
            driver="GTiff",
            width=width,
            height=height,
            count=1,
            dtype="uint8",
            crs="EPSG:3035",
            transform=affine,
            nodata=0,
            tiled=True,
            compress="DEFLATE",
        ) as dst:
            dst.write(classified, 1)
            dst.update_tags(
                source_dataset=source_dataset,
                attribution=attribution,
                source_file=raw.name,
                source_url=(
                    cfg["zenodo"]["url"]
                    if source_dataset == "CLC2018_Zenodo"
                    else cfg["aquainfra_url"]
                    if source_dataset == "CLC2018_AquaINFRA"
                    else ""
                ),
                source_sha256=(
                    cfg["zenodo"]["sha256"] if source_dataset == "CLC2018_Zenodo" else ""
                ),
                modified="AOI clipped; reclassified to six classes",
                source_variant=(
                    "CLC2018 status layer"
                    if source_dataset == "CLC2018_Zenodo"
                    else "EEA accounting layer"
                    if source_dataset.startswith("CLC2018")
                    else "WorldCover"
                ),
            )
        raster_copy(
            temporary,
            partial,
            driver="COG",
            compress="DEFLATE",
            blocksize=512,
            overview_resampling="NEAREST",
        )
        partial.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
        partial.unlink(missing_ok=True)
    preview = ROOT / "out/landcover_preview.png"
    preview.parent.mkdir(exist_ok=True)
    with rasterio.open(output) as src:
        scale = max(width, height) / 1400
        codes = src.read(
            1,
            out_shape=(max(1, round(height / scale)), max(1, round(width / scale))),
            resampling=Resampling.nearest,
        )
    preview.write_bytes(png(codes))
    counts = np.bincount(classified.ravel(), minlength=7)[1:7]
    return {
        "path": str(output),
        "size_mb": round(output.stat().st_size / 1e6, 2),
        "shape": [height, width],
        "resolution_m": resolution,
        "source_dataset": source_dataset,
        "valid_share": float((classified > 0).mean()),
        "class_shares": dict(zip(CLASSES, (counts / counts.sum()).tolist(), strict=True)),
        "preview": str(preview),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path)
    parser.add_argument(
        "--source", choices=("auto", "zenodo", "aquainfra", "directory", "image"), default="auto"
    )
    parser.add_argument("--source-dataset", choices=DATASETS, default=None)
    parser.add_argument("--encoding", choices=("auto", "native", "ordinal"), default="auto")
    args = parser.parse_args()
    if args.raw is None and args.source_dataset == "ESA_WorldCover_2021":
        parser.error("--source-dataset ESA_WorldCover_2021 requires --raw with WorldCover data")
    start = time.perf_counter()
    cfg, aoi = load_params()["landcover"], load_params()["aoi"]
    output = ROOT / cfg["path"]
    cache = output.parent / "raw"
    raw = args.raw
    source_dataset = args.source_dataset or "CLC2018"
    if raw is None:
        bounds = transform_bounds(
            4326,
            3035,
            aoi["lon_min"],
            aoi["lat_min"],
            aoi["lon_max"],
            aoi["lat_max"],
            densify_pts=101,
        )
        errors = []
        for source in ("zenodo", "aquainfra") if args.source == "auto" else (args.source,):
            try:
                if source == "zenodo":
                    raw = zenodo_source(cache, cfg)
                    source_dataset = "CLC2018_Zenodo"
                elif source == "aquainfra":
                    raw = aquainfra_source(
                        cache, cfg, (aoi["lon_min"], aoi["lat_min"], aoi["lon_max"], aoi["lat_max"])
                    )
                    source_dataset = "CLC2018_AquaINFRA"
                else:
                    raw = (
                        directory_source(cache, cfg)
                        if source == "directory"
                        else image_source(cache, cfg, bounds)
                    )
                    source_dataset = "CLC2018"
                print(f"Source worked: {source}", flush=True)
                break
            except LoginRequired:
                raise
            except (OSError, ValueError, RuntimeError) as error:
                errors.append(f"{source}: {error}")
                print(errors[-1], flush=True)
        if raw is None:
            raise SystemExit("Land-cover sources unavailable: " + "; ".join(errors))
    report = build(raw, output, source_dataset=source_dataset, encoding=args.encoding)
    report["elapsed_s"] = round(time.perf_counter() - start, 2)
    print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    main()
