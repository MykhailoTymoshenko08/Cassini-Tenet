# Casinni

**DriftWatch.** Turns wind forecasts, radar contacts and Copernicus land data into ground action against contraband balloons from Belarus: where the cargo lands, which road the crew takes, and which entries to block to catch the pickup.

Project context: [docs/context.md](docs/context.md). Frontend API contract: [docs/api.md](docs/api.md). Parameters: [config/params.yaml](config/params.yaml).

## Layout

```
api/          FastAPI app; one router per endpoint
  schemas.py  frontend contract (see docs/api.md)
  providers/  model interface; MockProvider serves synthetic data for now
core/         Python library
  wind/       ERA5 / ECMWF download, caching, 4D interpolation
  sim/        balloon trajectory ensemble (forward / backward)
  grid/       probability grids, GeoJSON export
  routing/    OSM road graph, max-coverage patrol placement
  history/    finds dataset, geocoding, validation metrics
config/       params.yaml (all model and operational defaults)
data/         local cache, git-ignored except data/history/finds.csv
scripts/      data download / preprocessing; export_openapi.py writes docs/openapi.json
frontend/     owned by the frontend dev (tooling not chosen yet)
tests/
```

## Setup

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync                      # Python 3.12 venv + deps
```

ERA5 downloads need a free [Copernicus CDS](https://cds.climate.copernicus.eu) account: accept the ERA5 licences and put your key in `~/.cdsapirc`. Never commit it.

## Run

```bash
uv run uvicorn api.main:app --reload     # API on :8000, docs at /docs
```

Port 8000 taken? Add `--port 8010`. CORS allows all origins by default; restrict with `CORS_ORIGINS=http://localhost:5173,...`.

## Test

```bash
uv run pytest
```
