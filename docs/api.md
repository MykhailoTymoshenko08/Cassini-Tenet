# API contract (frontend ↔ backend)

Machine-readable spec: [`openapi.json`](openapi.json) (regenerate with `uv run python scripts/export_openapi.py`; a test fails if it is stale). Live docs: `http://localhost:8000/docs`.
Generate client types with any OpenAPI tool, e.g. `npx openapi-typescript docs/openapi.json -o src/api.d.ts`.

## Status: mock data

Models do not exist yet. Every model-backed endpoint is served by `MockProvider`: **synthetic, deterministic data** (same request → same response) with the final shapes. Responses carry `meta.source`:

- `"mock"`: placeholder. Never present it as a forecast.
- `"model"`: real output (later).

Shapes stay stable when models arrive; only values change.

## Conventions

| Topic | Rule |
|---|---|
| Base path | `/api` |
| Coordinates | EPSG:4326. GeoJSON order is **`[lon, lat]`**. Query/body params use named `lat`, `lon`. |
| `night` | `YYYY-MM-DD`, the date of the **evening** the night starts (Europe/Vilnius). Window: 18:00 that day → 08:00 next day. |
| Times | ISO 8601 with offset, e.g. `2025-10-03T22:00:00+03:00`. Send an offset; responses always include one. |
| Units | probability 0–1, risk index 0–100, speed m/s, distance km, duration min, cell size km or m (field name says which). |
| Grids | GeoJSON `FeatureCollection` of square `Polygon` cells. **Sparse**: only cells holding the top 99 % of probability mass, capped by `max_cells`. Missing cell = ~0. |
| Compression | Responses > 1 KB are gzipped when the client sends `Accept-Encoding: gzip` (browsers do). |
| CORS | All origins by default; backend sets `CORS_ORIGINS` to restrict. |

### Errors

FastAPI default body: `{"detail": "..."}`.

| Code | When |
|---|---|
| 404 | No data for the requested night (`{"detail": "no data for night 2019-01-01"}`) |
| 422 | Invalid parameters. `detail` is a string, or for schema errors a list of `{loc, msg, type}` |
| 500 | Bug: report it |

Mock serves nights from 2023-01-01 to today + 7 days.

## Common objects

```jsonc
// Meta: on every model-backed response
{ "source": "mock", "generated_at": "2026-11-28T10:00:00Z", "wind_source": "ERA5" }
// wind_source: "ERA5" (past nights) | "ECMWF-ENS" | "HRES" (forecasts) | "none"
```

## Endpoints

| Method | Path | Feature | Purpose |
|---|---|---|---|
| GET | `/health` | | Liveness, version, provider |
| GET | `/config` | | AOI, defaults, demo nights, patrol stations. Load once at startup |
| GET | `/nights` | F6 | Risk per night: night selector, 7-day outlook |
| GET | `/forecast` | F1, F6 | Balloon landing heat-map + risk for one night |
| POST | `/observe` | F7 | Forecast re-computed on a reported crossing |
| POST | `/patrols` | F2 | Patrol positions, routes, coverage vs baseline |
| GET | `/backtrack` | F4 | Launch-zone density from a find |
| GET | `/drones` | F5 | Drone touchdown hotspots for one night |
| GET | `/validate` | F3 | Hit-rate scores vs baselines over a date range |
| GET | `/finds` | | Historical finds overlay (real data, never mocked) |

### GET /api/health

```json
{ "status": "ok", "version": "0.1.0", "provider": "mock" }
```

### GET /api/config

```jsonc
{
  "aoi": { "lon_min": 22.5, "lon_max": 28.5, "lat_min": 53.0, "lat_max": 56.5 },
  "timezone": "Europe/Vilnius",
  "balloon_cell_km": 1, "drone_cell_m": 250,
  "demo_nights": ["2025-10-03", "2025-10-21", "2025-10-26", "2025-11-28", "2026-01-27"],
  "defaults": { "n_runs": 1000, "n_patrols": 6, "helper_time_min": [10, 45], "observe_radius_km": 10 },
  "stations": { "type": "FeatureCollection", "features": [
    { "type": "Feature", "id": "vilnius", "geometry": { "type": "Point", "coordinates": [25.28, 54.687] },
      "properties": { "id": "vilnius", "name": "Vilnius" } }
  ]}
}
```

`stations` are placeholder town centres, not real border-guard posts.

### GET /api/nights?from=&to=

`from` defaults to today and `to` to `from` + 7 days. Max span is 120 days. Nights without data are omitted.

```jsonc
{ "nights": [
    { "night": "2025-10-03", "balloon_risk": 52.7, "drone_risk": 31.0, "wind_from_by": true, "is_demo": true }
  ], "meta": { ... } }
```

### GET /api/forecast?night=&n_runs=1000&max_cells=5000

`n_runs` 100–5000, `max_cells` 100–20000.

```jsonc
{
  "night": "2025-10-03",
  "window": { "start": "2025-10-03T18:00:00+03:00", "end": "2025-10-04T08:00:00+03:00" },
  "risk_index": 52.7,
  "risk_hourly": [ { "time": "2025-10-03T18:00:00+03:00", "risk": 4.1 } ],   // 15 hourly values
  "wind": [ { "level_hpa": 850, "speed_ms": 9.4, "dir_from_deg": 135 } ],   // 850, 700, 500
  "cell_size_km": 1,
  "grid": { "type": "FeatureCollection", "features": [
    { "type": "Feature", "id": 81234,
      "geometry": { "type": "Polygon", "coordinates": [[[25.1, 54.6], [25.116, 54.6], [25.116, 54.609], [25.1, 54.609], [25.1, 54.6]]] },
      "properties": { "p": 0.00041, "eta": "2025-10-04T01:12:00+03:00" } }
  ]},
  "grid_mass": 0.83,            // sum of p over returned cells (< 1 when capped)
  "stats": { "n_runs": 1000, "share_landed_lt": 0.74, "share_back_to_by": 0.15, "share_other": 0.11, "flagged_runs": 2 },
  "conditioned_on": null,       // ObservationIn when returned by /observe
  "meta": { ... }
}
```

Cell `id` is stable for a given grid, so you can diff two responses by `id`. A full response at 5000 cells is about 1.3 MB raw, much less gzipped. Lower `max_cells` for previews.

### POST /api/observe?n_runs=&max_cells=

Body (`radius_km` optional, default 10):

```json
{ "night": "2025-10-03", "lat": 54.6, "lon": 25.6, "time": "2025-10-03T22:00:00+03:00", "radius_km": 10 }
```

Response: same `Forecast` shape, with `conditioned_on` set to the body. The zone becomes narrower.

### POST /api/patrols

```jsonc
{
  "night": "2025-10-03",
  "units": [ { "id": "A", "lat": 54.3, "lon": 25.4 } ],   // optional; default = first n_patrols stations
  "n_patrols": 6,                                         // optional; used only when units is omitted
  "helper_time_min": [10, 45],                            // optional; [lo, hi], lo < hi
  "observation": null                                     // optional ObservationIn: plan on the conditioned forecast
}
```

```jsonc
{
  "night": "2025-10-03",
  "positions": { "type": "FeatureCollection", "features": [
    { "type": "Feature", "id": "A", "geometry": { "type": "Point", "coordinates": [25.52, 54.41] },
      "properties": { "unit_id": "A", "coverage": 0.21 } } ]},          // marginal coverage this unit adds
  "routes": { "type": "FeatureCollection", "features": [
    { "type": "Feature", "id": "A", "geometry": { "type": "LineString", "coordinates": [[25.4, 54.3], [25.52, 54.41]] },
      "properties": { "unit_id": "A", "distance_km": 19.3, "duration_min": 24.3 } } ]},
  "expected_coverage": 0.63,    // share of tonight's cargo reachable before helpers, with plan
  "baseline_coverage": 0.19,    // same, patrols parked at their start points
  "meta": { ... }
}
```

Routes are straight lines for now and will become road paths. Treat `coordinates` as a polyline of any length.

### GET /api/backtrack?lat=&lon=&time=&max_cells=3000

```jsonc
{
  "find": { "type": "Point", "coordinates": [25.0, 54.5] },
  "time": "2025-10-04T02:00:00+03:00",
  "cell_size_km": 2,
  "launch_density": { "type": "FeatureCollection", "features": [ /* Polygon cells, properties: { "p": 0.0012 } */ ] },
  "hotspots": { "type": "FeatureCollection", "features": [
    { "type": "Feature", "id": 1, "geometry": { "type": "Point", "coordinates": [25.9, 53.9] },
      "properties": { "rank": 1, "p": 0.37, "radius_km": 15 } } ]},
  "meta": { ... }
}
```

### GET /api/drones?night=&max_cells=3000

```jsonc
{
  "night": "2025-10-03",
  "drone_risk": 47.7,
  "p_fly": 1.0,                 // weather gate: 1 calm, 0.5 marginal, 0.1 bad
  "cell_size_m": 250,
  "hotspots": { "type": "FeatureCollection", "features": [ /* Polygon cells, properties: { "p": 0.0009, "score": -3.2 } */ ] },
  "weights": { "dist_border": 1.0, "landcover": 1.0, "minor_road": 1.0, "settlement": 1.0, "border_infra": 1.0, "slope": 1.0, "historical_kde": 1.0 },
  "meta": { ... }
}
```

### GET /api/validate?from=&to=

Both parameters are required.

```jsonc
{
  "nights": [ { "night": "2025-10-03", "n_finds": 11, "hit_top10": 0.36, "hit_top20": 0.52, "hit_top30": 0.66, "area_norm_score": 2.8 } ],
  "summary": { "hit_rate_top10": 0.33, "hit_rate_top20": 0.5, "hit_rate_top30": 0.63,
               "baseline_climatology_top20": 0.3, "baseline_single_traj_top20": 0.22 },
  "meta": { ... }
}
```

### GET /api/finds?from=&to=&kind=balloon|drone

All parameters are optional. Reads `data/history/finds.csv`, which is empty until the dataset is filled.

```jsonc
{ "finds": { "type": "FeatureCollection", "features": [
  { "type": "Feature", "id": 0,
    "geometry": null,           // null when only the district is known; else Point
    "properties": { "date": "2025-10-04", "night": "2025-10-03", "kind": "balloon",
                    "district": "Šalčininkai", "village": null, "count": 3, "cargo": "cigarettes",
                    "precision": "district", "source_url": "https://..." } } ]}}
```

`precision` is `point` (exact coordinates), `village` (village centre) or `district` (no geometry; match on `district` name).

## Typical UI flow

1. At startup, call `GET /config` and `GET /nights` to get the next 7 days, plus `from`/`to` around the `demo_nights`.
2. When a night is selected, call `GET /forecast`, `GET /drones` and `GET /finds?from=night&to=night+1`.
3. "Plan patrols": `POST /patrols` with `{night}` or with the user's units.
4. Map click "radar crossing": `POST /observe`, then `POST /patrols` with `observation`.
5. Click a find: `GET /backtrack`.
6. Validation panel: `GET /validate`.
