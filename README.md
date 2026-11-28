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
| `LANDCOVER_BACKEND` | `mock` | Land-cover layer and summary (only `mock` for now) |
| `CORS_ORIGINS` | `http://localhost:3000,http://localhost:5173` | Comma-separated allowed origins; `*` allows any |
| `CASINNI_PARAMS` | `config/params.yaml` | Alternative parameter file |
| `FINDS_CSV` | `data/history/finds.csv` | Alternative finds dataset (tests and examples use `tests/fixtures/finds_sample.csv`) |

Regenerate the frontend contract files after any schema or mock change:

```bash
uv run python scripts/export_contracts.py             # contracts/openapi.json, examples/*.json, types.ts (uses npx)
uv run python scripts/export_contracts.py --no-types  # skip TypeScript generation
```

Tests fail when `contracts/openapi.json` or the examples are stale.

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
- The server loads the graph in the background at startup (about 9 s). Until it is loaded, or if the file is missing, `/plan` uses the mock and says so in `meta.source`.
- Speeds, walking and checkpoint parameters: `routing` in `config/params.yaml`.

## Test

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
```
