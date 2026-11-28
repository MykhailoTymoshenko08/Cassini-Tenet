# Casinni

**DriftWatch.** Turns wind forecasts, radar contacts and Copernicus land data into ground action against contraband balloons from Belarus: where the cargo lands, which road the crew takes, and which entries to block to catch the pickup.

Project context: [docs/context.md](docs/context.md). Frontend API contract: [docs/CONTRACTS.md](docs/CONTRACTS.md). Parameters: [config/params.yaml](config/params.yaml).

## Layout

```
api/          FastAPI app (main.py)
  v1/         /api/v1: frontend contract (docs/CONTRACTS.md)
    schemas/  Pydantic models: source of truth for the contract
    services/ ModelAdapter, RoutingService, LandCoverService interfaces + real geometry code
    mocks/    deterministic mock generators behind those interfaces
    routers/  one router per endpoint
    store.py  in-memory simulations by simulation_id
core/         Python library
  wind/       ERA5 / ECMWF download, caching, 4D interpolation
  sim/        balloon trajectory ensemble (forward / backward)
  grid/       probability grids, GeoJSON export
  routing/    OSM road graph, max-coverage patrol placement
  history/    finds dataset, geocoding, validation metrics
config/       params.yaml (all model and operational defaults)
data/         local cache, git-ignored except data/history/finds.csv
scripts/      data download / preprocessing; export_contracts.py writes contracts/
contracts/    openapi.json, types.ts, examples/*.json (generated, do not edit)
frontend/     owned by the frontend dev (tooling not chosen yet)
tests/
```

## Setup

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync                      # Python 3.12 venv + deps
```

ERA5 downloads need a free [Copernicus CDS](https://cds.climate.copernicus.eu) account: accept the ERA5 licences and put your key in `~/.cdsapirc`. Never commit it.

## Run the backend

```bash
uv sync                                   # install (Python 3.12 venv + deps)
uv run uvicorn api.main:app --reload      # API on :8000; Swagger UI at /docs
```

Port 8000 taken? Add `--port 8010`. Every endpoint is under `/api/v1`. Try `curl localhost:8000/api/v1/health`.

| Env var | Default | Meaning |
|---|---|---|
| `MODEL_BACKEND` | `mock` | `mock` or `real` (`real` returns 501 until the ML model is wired in `api/v1/services/model_adapter.py`) |
| `ROUTING_BACKEND` | `mock` | Crew routes and checkpoints: `mock` or `osm` (see "Run with real routing") |
| `LANDCOVER_BACKEND` | `mock` | Land-cover layer and summary: `mock` or `corine` (offline raster; see below) |
| `CORS_ORIGINS` | `http://localhost:3000,http://localhost:5173` | Comma-separated allowed origins; `*` allows any |
| `CASINNI_PARAMS` | `config/params.yaml` | Alternative parameter file |
| `FINDS_CSV` | `data/history/finds.csv` | Alternative finds dataset (tests and examples use `tests/fixtures/finds_sample.csv`) |
| `FINDS_DB` | `data/reports/finds.db` | SQLite file for field reports (`POST /finds`); git-ignored, WAL mode, created on startup. `:memory:` for throw-away runs |
| `DEMO_MODE` | unset | `1` enables `DELETE /api/v1/finds?origin=field_report` (demo reset); otherwise it returns 403 |

Regenerate the frontend contract files after any schema or mock change:

```bash
uv run python scripts/export_contracts.py             # contracts/openapi.json, examples/*.json, types.ts (uses npx)
uv run python scripts/export_contracts.py --no-types  # skip TypeScript generation
```

Tests fail when `contracts/openapi.json` or the examples are stale.

## Report find

A border guard taps "Report find" on the phone; the browser sends the GNSS fix (`coords.accuracy` as `accuracy_m`). In the laptop demo the position is a map click (`position_source: "map_click"`, labelled synthetic). The backend stores the find in SQLite, backtracks it through the `ModelAdapter` and returns the launch zone in Belarus:

```bash
curl -s localhost:8000/api/v1/finds -H 'content-type: application/json' -d '{
  "lat": 54.376, "lon": 25.169, "time": "2025-10-05T00:20:00+03:00", "accuracy_m": 15,
  "position_source": "map_click", "client_request_id": "demo-1"}'
curl -s 'localhost:8000/api/v1/finds?origin=field_report'
curl -s localhost:8000/api/v1/launch-stats
DEMO_MODE=1 uv run uvicorn api.main:app   # then: curl -X DELETE 'localhost:8000/api/v1/finds?origin=field_report'
```

Every report appears in `GET /finds`, counts in `/validate` for its night and updates `GET /launch-stats`. That is aggregated launch-area evidence, not model training. The UI shows "Position: GNSS (Galileo-enabled)", never "Galileo verified": the browser does not say which constellation produced the fix. Contract: [docs/CONTRACTS.md](docs/CONTRACTS.md#report-find-post-finds).

## Run with real routing

`/plan` can route on the real OSM road network instead of the mock:

```bash
uv run python scripts/build_road_graph.py               # once: demo bbox lon 24.0-26.3, lat 53.85-55.0
ROUTING_BACKEND=osm uv run uvicorn api.main:app --reload
```

- The builder downloads from Overpass (forest/farm tracks included) and writes `data/roads/demo_roads.pkl` (git-ignored). The demo bbox took about 27 min here, almost all of it Overpass download (179k nodes, 409k edges, 90 MB); re-runs reuse the Overpass cache in `data/roads/osmnx_cache/`.
- `--bbox aoi` builds the full AOI. It is much slower and may hit Overpass limits.
- The graph is clipped to Lithuania (+100 m; boundary from Nominatim, cached in `data/boundaries/lt.geojson`) and every node gets an `urban` flag from OSM built-up polygons (50 m buffer; residential polygons under 0.2 km² ignored). Removed Lithuanian nodes (not in the largest connected network) go to `out/removed_lt_nodes.geojson`.
- A full rebuild from the Overpass cache took about 38 min here (7.6 min parsing roads, about 19 min downloading built-up polygons the first time, the rest geometry). `uv run python scripts/build_road_graph.py --urban-only` recomputes only the `urban` flags in about 30 s.
- The cache key includes the Overpass timeout: keep `--timeout` at its default (300) or the cache is missed and everything is downloaded again.
- If Overpass times out, the builder retries without tracks and prints a warning.
- The server loads and warms routing/staging/cuts in the background. `/health.routing_status` reports loading/ready/unavailable. Requests never wait for loading; `/plan` uses the mock with a `meta.warnings` notice until ready. Missing files also use the mock. All crew/origin inputs and full route geometry are constrained to LT (+100 m), including fallback routes.
- Speeds, walking and checkpoint parameters: `routing` in `config/params.yaml`.

## Build land cover

```bash
uv run python scripts/build_landcover.py
```

The builder first tries the [Zenodo CLC2018 mirror](https://doi.org/10.5281/zenodo.13933243),
file `U2018_CLC2018_V2020_20u1_3digits.tif` (292,001,343 bytes), and verifies SHA256
`a4557694d92d5a6a69021a42f3f93be54e0eade2b99543d18c4c9b84a8b442ee`.
This is the CLC2018 status layer with native three-digit codes, not the accounting layer.
The dataset reports `source_dataset: "CLC2018_Zenodo"` in raster tags and API responses.
The mirror record declares CC BY 4.0. Neither source requires credentials. It caches raw
downloads in `data/landcover/raw/`, clips the configured AOI (23.0–27.5 E,
53.5–56.5 N), and writes `data/landcover/landcover_aoi.tif`: a single-band,
uint8 cloud-optimised GeoTIFF in equal-area EPSG:3035, 100 m pixels, nodata 0.
It prints size, resolution, valid coverage, class shares and elapsed time, and
writes `out/landcover_preview.png`. These artifacts are git-ignored.
The preview uses the EPSG:3035 grid; XYZ tiles are reprojected to EPSG:3857.

If Zenodo is unavailable, the builder reads only the AOI window from AquaINFRA's
`CLC2018ACC_V2018_20_cog.tif` over HTTP. This is the accounting layer and reports
`source_dataset: "CLC2018_AquaINFRA"`. The URL was discovered through the public
bucket listing with prefix `europe_clc_cog_raster/`. The cropped raw window is
cached locally; the full European COG is not downloaded.

Use `--source zenodo` or `--source aquainfra` to select a mirror explicitly.
`--source directory` and `--source image` retain the original public EEA sources,
which timed out during development. For an existing download, use
`--raw /path/to/source.tif --source-dataset CLC2018_Zenodo` (choose the actual source).
Ordinal CLC values 1–44 are detected and decoded using the documented CLC
nomenclature; native three-digit CLC codes need no conversion. Override detection
with `--encoding ordinal` or `--encoding native`. RGB images are rejected.
Failed builds preserve an existing output raster.

The six-class mapping, palette, data URLs and resolution live only in the
`landcover:` block of `config/params.yaml`. Forest includes transitional
woodland/shrub (CLC 324). Pixels outside the source coverage remain nodata:
CLC is not a full land-cover inventory for Belarus, despite the AOI crossing
the Lithuanian border. Inspect valid coverage before interpreting summaries.

Attribution: **© European Union, Copernicus Land Monitoring Service, CORINE Land
Cover 2018**. This is a clipped and reclassified derivative, not an official
six-class Copernicus product. The AquaINFRA accounting layer harmonises land-cover
change statistics and differs from the Zenodo status layer.
Show attribution, disclose modifications, and do not imply EU endorsement.
See the [EEA source metadata](https://sdi.eea.europa.eu/catalogue/datahub/api/records/5a5f43ca-1447-4ed0-b0a6-4bd2e17e4f4d/formatters/xsl-view?approved=true&language=eng&output=pdf).

CLC+ Backbone also offers a 10 m raster through CLMS, but is not selected here.
CLMS website/API downloads require EU Login. No WorldCover substitution happens
automatically. An independently obtained WorldCover 2021 raster can be processed
with `--raw /path/to/worldcover.tif --source-dataset ESA_WorldCover_2021`;
that path uses 30 m pixels and explicitly identifies ESA WorldCover in attribution.

## Run with real land cover

```bash
LANDCOVER_BACKEND=corine uv run uvicorn api.main:app --reload
curl http://localhost:8000/api/v1/layers/landcover
curl 'http://localhost:8000/api/v1/landcover/point?lat=54.3695&lon=25.1835'
```

`/layers/landcover` returns an absolute XYZ tile template for offline
`/api/v1/tiles/landcover/{z}/{x}/{y}.png` tiles (256×256, zoom 7–14), dataset,
pixel resolution, attribution and the shared six-class legend. Tiles use nearest
neighbour sampling, transparency for nodata, and an in-memory LRU (256 tiles).
The optional EEA WMS alternative requires internet access and uses its own CLC
palette; it is a separately published status-layer service.

`/simulate` and `/assimilate` use the raster for area shares within their 0.8
contours. Boundary pixels contribute their intersection area in EPSG:3035;
nodata does not enter the denominator. A polygon with no valid raster coverage
falls back to the mock. Missing, unreadable or invalid raster data also falls
back to the mock with `meta.source: "mock"` and a placeholder layer. Restart the
server after building/replacing a raster. Read/coverage failures affect only their request.
Mock remains the default. Contract examples always use mock backends.

ML code can use the raster without importing or starting the API:

```python
from core.landcover import classes_at, is_urban, summary
from shapely.geometry import box

classes_at([25.1835, 25.279], [54.3695, 54.687])
is_urban([25.1835, 25.279], [54.3695, 54.687])
summary(box(25.17, 54.36, 25.20, 54.38))
```

These Python helpers read real data and raise on missing/invalid rasters or empty
summary coverage. Point arrays return `other` for nodata. The debug point endpoint
instead returns `class: null, data_available: false` outside real coverage.
`is_urban` is available for future checkpoint filtering; routing is not wired to it.

## Test

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

## Reproduce the review follow-up

With existing offline graph and CORINE raster files (no download or graph rebuild):

```bash
CASINNI_PARAMS=/path/to/local-params.yaml uv run pytest -q -rs
CASINNI_PARAMS=/path/to/local-params.yaml uv run python scripts/review_demo_e2e.py --out out/review_fixes
```

The params override can point `routing.graph_path` and `landcover.path` to existing files.
The demo runs station and pre-night forecast staging, records cold/warm/cached ASGI API
timings, all seven cut-radius sizes, staffed closure/leakage, margins, and GeoJSON.
Use a fresh output directory. The trajectory model and all demo inputs remain synthetic;
forecast staging uses the original prior and does not guarantee a win after a distant contact.

The default six-crew demo fleet is synthetic: three VSAT crews near the border and three police patrols inland. `POST /api/v1/stage` places them before radar contact using the forecast; `/plan` uses those forecast positions by default. Send `staging: "stations"` for the base-position comparison.

Planning does not predict collector positions or arrival times. Road-access checkpoints use zone geometry and surrounding roads; crew ETA is the operational timing measure. Legacy collector fields remain in the API as empty or null compatibility values.
