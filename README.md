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
| `ROUTING_BACKEND` | `mock` | Crew routes and checkpoints (only `mock` for now) |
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

## Test

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
```
