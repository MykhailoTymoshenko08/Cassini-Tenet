# DriftWatch API contract v1 (frontend ↔ backend)

- **Base URL:** `http://localhost:8000/api/v1`. Live docs are at `http://localhost:8000/docs`.
- **Source of truth:** the Pydantic models in [`api/v1/schemas/`](../api/v1/schemas/).
- **Machine-readable files:**
  - [`contracts/openapi.json`](../contracts/openapi.json): the OpenAPI schema.
  - [`contracts/types.ts`](../contracts/types.ts): TypeScript types (from `openapi-typescript`).
  - [`contracts/examples/`](../contracts/examples/): one real request and response per endpoint.
- **Regenerate:** `uv run python scripts/export_contracts.py`. A test fails if `openapi.json` or the examples are stale.

The example files come from the actual mocks, not from hand-written JSON. They follow the demo flow: `simulate`, then `assimilate`, then `plan`, then `backtrack`, then `finds` and `validate`. The ids chain from one call to the next.

- The examples use `n_particles: 200` to keep the files small. The server default stays 2000.
- `finds` and `validate` read [`tests/fixtures/finds_sample.csv`](../tests/fixtures/finds_sample.csv), which is **sample data** (ids `SAMPLE-…`), not real finds.

## Status: mock data

The trajectory model, road routing and land-cover raster do not exist yet. Every endpoint returns **deterministic synthetic data in the final format**: the same request always gives the same response, apart from `meta`. When the real logic arrives, the values change and the shapes stay the same.

| Part | Now | Later (`TODO(real)`) |
|---|---|---|
| Particles, contours, heatmap, stats | `mocks/trajectories.py`: elongated cloud drifting SE→NW from Belarus toward Vilnius | ML model through `RealModelAdapter` (`MODEL_BACKEND=real`) |
| Radar assimilation | Mock particle filter: weights by distance, zone shrinks downwind of the contact | Real particle filter in the model |
| Backtrack | Upwind cone from the find | ERA5 back-trajectories |
| Routes | Wiggly polyline, speed depends on trip length. **`ROUTING_BACKEND=osm`: real OSM shortest paths and ETAs** (see below). | — |
| Checkpoints | Angular sectors on a ring 1.5 km outside the zone, greedy max coverage. `road_name` ends with `(mock)`. **`ROUTING_BACKEND=osm`: route-hitting on the OSM graph, min-cut for small zones.** | — |
| Finds positions (`/finds`, `/validate`) | Municipality centroid plus deterministic jitter; for `district-set`, the centroid of the union of the municipalities (`geocoded: false`). The CSV rows themselves are real data. | Geocode `place` (OSM), real municipality polygons |
| Land cover (summary, target access) | Hashed 2 km patches, urban around Vilnius | CORINE CLC2018 raster |
| Land-cover map layer | Placeholder URL, `placeholder: true` | CORINE WMS or XYZ tiles |
| LT/BY borders (used in stats) | Coarse polygons, accurate to about 5 km | GISCO boundaries |
| Contour and heatmap computation | **Real code** (KDE, HPD contours) | Same code |

`meta.source` is `"mock"` whenever any part of a response is mock. Never present such data as a forecast.

## Conventions

| Topic | Rule |
|---|---|
| Geometry | GeoJSON (RFC 7946), EPSG:4326. Coordinate order is **`[lon, lat]`**. Request bodies use named `lat` and `lon` fields. Polygon exterior rings are counter-clockwise. Coordinates have 5 decimals (about 1 m). |
| Feature ids | Every `Feature` has an `id`, unique within its collection. Ids are integers where possible, so MapLibre `feature-state` works. |
| Times | ISO 8601 with a timezone. Responses are always UTC (`…Z`). Requests **must** include an offset (`+03:00` or `Z`). |
| `night` | `YYYY-MM-DD`, the date of the **evening** the night starts (Europe/Vilnius). `2025-10-04` is the night of 4→5 October. |
| Units | The field name carries the unit: `_km`, `_km2`, `_min`, `_m`, `_ms`. Probabilities and shares are 0–1. `*_pct` fields are 0–100. |
| Compression | Responses over 1 KB are gzipped when the client sends `Accept-Encoding: gzip` (browsers do). `/simulate` is about 430 KB raw and about 50 KB gzipped. |
| CORS | Allowed origins default to `http://localhost:3000` and `http://localhost:5173`. The backend changes this with the `CORS_ORIGINS` env var. |
| Request id | Optionally send an `X-Request-ID` header (1–64 chars, `[A-Za-z0-9._-]`). It is echoed in `meta.request_id` and in the response header. Without it, the server generates one. Quote it in bug reports. |
| State | Simulations are kept **in memory** (last 256). After a server restart, `/assimilate` and `/plan` return 404 `simulation_not_found`. Call `/simulate` again. |
| Determinism | The same input gives the same output, including `simulation_id`. Only `meta.request_id` and `meta.generated_at` change. |

### `meta` (on every successful response)

```json
{ "request_id": "e6a58a7c…", "generated_at": "2026-11-28T14:19:22.45Z", "source": "mock", "api_version": "1.0", "synthetic": false }
```

| Field | Type | Meaning |
|---|---|---|
| `request_id` | string | Request id, also sent in the `X-Request-ID` header |
| `generated_at` | datetime (UTC) | Server time |
| `source` | `"mock"` \| `"model"` | `"mock"` = placeholder data |
| `api_version` | `"1.0"` | Contract version |
| `synthetic` | bool | **The UI must show a "synthetic" label when this is true.** It means the result is built on made-up inputs: a synthetic radar observation, synthetic crews, or a simulation derived from one. It is true on `/scenarios` (synthetic crews), on `/assimilate` with `observation.synthetic: true` and anything planned from it, and on `/plan` with any `crew.synthetic: true` (the default). |

### Errors

Every error uses one shape, with the matching HTTP status:

```json
{ "error": { "code": "simulation_not_found", "message": "unknown simulation_id 'sim_x' (…)", "details": { "simulation_id": "sim_x" } } }
```

| HTTP | `code` | When |
|---|---|---|
| 404 | `simulation_not_found` | Unknown or expired `simulation_id` |
| 404 | `night_not_available` | Night outside the data range (mock: 2023-01-01 to today + 7 days) |
| 404 | `not_found` | Unknown URL |
| 503 | `finds_dataset_invalid` | `data/history/finds.csv` is missing required columns or has an invalid `type`, `precision`, `country` or date |
| 405 | `method_not_allowed` | Wrong HTTP method |
| 422 | `validation_error` | Schema error. `details` is a list of `{loc, msg, type}` |
| 422 | `outside_aoi` | A point is outside the area of interest (lon 23.0–27.5, lat 53.5–56.5) |
| 422 | `outside_night` | Observation time is not between 12:00 local on the night's date and 12:00 the next day |
| 422 | `duplicate_crew_id`, `no_collector_origins`, `unknown_level`, `not_a_forward_simulation` | Invalid `/plan` or `/assimilate` input |
| 501 | `backend_not_available` | `MODEL_BACKEND=real` (or the routing/land-cover equivalent) is set but not implemented yet |
| 500 | `internal_error` | Bug. Report it with the `request_id` |

Switch on `code`, not on `message`. New codes may be added later.

## Typical UI flow

1. At startup, call `GET /scenarios` to get nights, crews, collector origins, the airport and map bounds. Call `GET /layers/landcover` for the layer config and legend.
2. When the user picks a night, call `POST /simulate {night}`. Draw the heatmap and contours, and show the stats and the airport risk.
3. When the user enters a radar contact (map click plus a time), call `POST /assimilate {simulation_id, observation}`. Show the before/after area. The response has a **new** `simulation_id`.
4. For "Plan interception", call `POST /plan {simulation_id, crews}`. Use the id from step 3 to plan on the shrunk zone, or the id from step 2 to plan on the full zone. Draw the routes, checkpoints, target and KPIs.
5. For "Cargo found", call `POST /backtrack {find}`. Draw the launch contours and hotspots, which are mostly in Belarus.
6. History overlay: `GET /finds?night=…`. Validation panel: `POST /validate {simulation_id}`, showing `scored` and `district_lift`.

---

## `GET /health`

Liveness check and the active backends.

| Field | Type | Meaning |
|---|---|---|
| `status` | `"ok"` | |
| `model_backend` | `"mock"` \| `"real"` | `MODEL_BACKEND` env var |
| `routing_backend` | `"mock"` \| `"real"` \| `"osm"` | `ROUTING_BACKEND` env var. With `osm` but no road graph on disk, `/plan` falls back to the mock and its `meta.source` is `"mock"`. |
| `landcover_backend` | `"mock"` \| `"real"` \| `"corine"` | `LANDCOVER_BACKEND` env var; `corine` reports `mock` if its raster is unavailable |
| `version` | string | Backend package version |
| `meta` | Meta | |

## `GET /scenarios`

Preset demo data. Load it once at startup. `meta.synthetic` is `true` because the crews are synthetic.

| Field | Type | Meaning |
|---|---|---|
| `nights[]` | `{night: date, label: string, balloons_reported: int \| null, demo_observation: Observation \| null}` | Demo nights. The first is `2025-10-04` ("First Vilnius Airport closure, 25 balloons"). `demo_observation` is the **synthetic** radar contact to send to `/assimilate` in the demo (same shape as the `/assimilate` `observation`). For 2025-10-04 it is in Rūdninkai forest, Šalčininkai district. |
| `crews[]` | `{id, name, lat, lon, synthetic: true}` | Synthetic patrol crews near Šalčininkai, Varėna, the Vilnius district and Eišiškės. Pass them to `/plan`. |
| `collector_origins[]` | `{name, lat, lon}` | Likely places the cargo collectors drive from: Vilnius, Šalčininkai, Eišiškės |
| `airport` | `{name, lat, lon, buffer_km}` | Vilnius Airport, 54.6341 N 25.2858 E, 10 km risk buffer. Draw the buffer as a circle. |
| `bounds` | `{lon_min, lon_max, lat_min, lat_max}` | Area of interest. Use it for `fitBounds` as `[[lon_min, lat_min], [lon_max, lat_max]]`. |
| `defaults` | `{n_particles, sigma_km, n_checkpoints, target_level, contour_levels}` | Default values for the UI controls |
| `meta` | Meta | |

## `POST /simulate`

Monte-Carlo landing forecast for one night.

**Request**

| Field | Type | Default | Meaning |
|---|---|---|---|
| `night` | date | required | Evening date |
| `n_particles` | int, 100–20000 | 2000 | Number of particles to simulate. The response returns at most 2000. |
| `seed` | int ≥ 0 | derived from `night` | Random seed. The same seed gives the same result. |
| `params` | object | `{}` | Free-form. Passed through to the model unchanged. |

**Response**

| Field | Type | Meaning |
|---|---|---|
| `simulation_id` | string | Pass it to `/assimilate` and `/plan` |
| `night` | date | |
| `seed` | int | Seed actually used |
| `n_particles` | int | Number simulated. Can be more than the number of features returned. |
| `particles` | FeatureCollection of Point | Landing points, at most 2000. Properties below. |
| `contours` | FeatureCollection of Polygon \| MultiPolygon | 3 features, ascending `level`. Properties below. |
| `heatmap` | FeatureCollection of Point | Density grid cell centres, at most 800, with `intensity` |
| `stats` | object | See below |
| `landcover_summary` | `{forest, agricultural, wetland, urban, water, other}` | Area shares inside the **0.8** contour. They sum to 1. |
| `meta` | Meta | |

`particles[].properties`:

| Field | Type | Meaning |
|---|---|---|
| `id` | int | Stable within the simulation |
| `weight` | 0–1 | Weights of the returned particles sum to 1 |
| `landed_at` | datetime \| null | Landing time, UTC |
| `flight_duration_min` | number \| null | Launch to landing, minutes |

`contours[].properties`:

| Field | Type | Meaning |
|---|---|---|
| `level` | 0.5 \| 0.8 \| 0.95 | Probability mass inside the contour. A higher level means a larger area, and each level contains the lower ones. "Zone 80%" is `level: 0.8`. |
| `area_km2` | number | Area of the contour |

`stats`:

| Field | Type | Meaning |
|---|---|---|
| `zone80_area_km2` | number | Area of the 0.8 contour |
| `airport_risk.probability` | 0–1 | Share of trajectories that cross the airport buffer |
| `airport_risk.buffer_km` | number | Buffer radius (10) |
| `share_in_lithuania` | 0–1 | Share of landings inside Lithuania |
| `share_back_to_belarus` | 0–1 | Share of landings inside Belarus |
| `share_outside_lithuania` | 0–1 | Share of landings in **other countries** (Latvia, Poland, Russia). It **excludes** Belarus. |

The three shares are mutually exclusive and **sum to 1**.

The mock prior 0.8 zone is a few hundred km²: 329 km² on 2025-10-04 with the default 2000 particles, 368 km² in the 200-particle example.

## `POST /assimilate`

Narrows the zone using one radar observation.

**Request**

| Field | Type | Default | Meaning |
|---|---|---|---|
| `simulation_id` | string | required | From `/simulate` |
| `observation.lat`, `.lon` | number | required | Contact position. Must be inside the AOI. |
| `observation.time` | datetime with offset | required | Must fall within the simulation's night (12:00 to 12:00 local) |
| `observation.altitude_m` | number \| null | null | Optional. The mock ignores it. |
| `observation.sigma_km` | number > 0 | 1.5 | Horizontal error (1σ) |
| `observation.synthetic` | bool | **true** | Set it to false only for a real radar contact |

**Response:** all `/simulate` fields for the **updated** zone, plus the fields below.

| Field | Type | Meaning |
|---|---|---|
| `simulation_id` | string | **New** id for the updated zone. Use it in `/plan`. |
| `parent_simulation_id` | string | The id that was passed in |
| `observation` | object | Echo of the request observation, normalised |
| `before_after.zone80_area_km2_before` | number | Area of the 0.8 contour before |
| `before_after.zone80_area_km2_after` | number | Area of the 0.8 contour after |
| `before_after.reduction_pct` | number, 0–100 | `100 × (before − after) / before` |

In the mock, the zone shrinks from about 330 km² to 5–20 km² just downwind of the contact. In `contracts/examples/assimilate.response.json` (200 particles) it drops from 368.42 to 10.23 km² (−97.2 %).

## `POST /plan`

Sends the best crew to the top-priority sector and finds road checkpoints that intercept the collector.

**Request**

| Field | Type | Default | Meaning |
|---|---|---|---|
| `simulation_id` | string | required | From `/simulate` or `/assimilate` |
| `crews[]` | `{id, lat, lon, synthetic?: bool = true}` | required, 1–50 | Crew positions. Ids must be unique. |
| `collector_origins[]` | `{name, lat, lon}` \| null | scenario origins | Where collectors drive from |
| `n_checkpoints` | int, 1–10 | 3 | Number of checkpoints |
| `target_level` | 0.5 \| 0.8 \| 0.95 | 0.8 | Contour to plan on |

**Response**

| Field | Type | Meaning |
|---|---|---|
| `simulation_id` | string | Echo |
| `target` | Feature of Point, `id: "target"` | Centroid of the top-priority 1 km sector inside the target contour. Priority = P(landing) × accessibility (land cover) × closeness of the nearest crew. |
| `target.properties.p` | 0–1 | Landing probability mass in that 1 km sector |
| `target.properties.access_type` | `"road"` \| `"track"` \| `"offroad"` | How the crew reaches the target |
| `routes` | FeatureCollection of LineString | **One per crew**, in request order. The `to_cargo` crew ends at the target; `to_checkpoint` crews end at their checkpoint. When `walk_min > 0`, the last segment is on foot. |
| `route_segments` | FeatureCollection of LineString | The same routes split by travel mode: per crew, one `drive` leg, then a `walk` leg if there is one. Properties below. |
| `checkpoints` | FeatureCollection of Point | **Up to** `n_checkpoints` points, in rank order. Fewer when the road network needs fewer (a min-cut of 2 nodes, or no path left to cover). |
| `collector_eta_min` | number | Fastest collector ETA to the target, minutes from now |
| `kpi` | object | See below |
| `meta` | Meta | `synthetic` is true if any crew is synthetic or the simulation came from a synthetic observation |

`routes[].properties`:

| Field | Type | Meaning |
|---|---|---|
| `crew_id` | string | |
| `eta_min` | number | `dispatch_min + drive_min + walk_min` |
| `dispatch_min` | number | Fixed dispatch delay (5 min, from config) |
| `drive_min` | number | Driving time |
| `walk_min` | number | Walk on foot for the last leg. 0 for `road` or `track` targets. |
| `distance_km` | number | Drive plus walk distance |
| `is_assigned` | bool | True for exactly one crew: the `to_cargo` crew |
| `role` | `"to_cargo"` \| `"to_checkpoint"` | The crew with the lowest ETA to the target goes to the cargo. The others go to checkpoints. |
| `checkpoint_rank` | int \| null | Rank of the checkpoint this crew drives to. `null` for `to_cargo`. |

Checkpoint assignment: rank 1 gets the remaining crew with the lowest ETA to it, then rank 2, and so on. With more crews than checkpoints, the extra crews double up, starting again at rank 1. For `to_checkpoint` crews, `eta_min` is the ETA to their checkpoint.

`route_segments[].properties`:

| Field | Type | Meaning |
|---|---|---|
| `crew_id` | string | |
| `mode` | `"drive"` \| `"walk"` | Travel mode of this leg |
| `minutes` | number | Travel time of this leg. It equals the route's `drive_min` or `walk_min`. The dispatch delay is not included. |

The legs join end to end: the walk leg starts at the last point of the drive leg.

`checkpoints[].properties`:

| Field | Type | Meaning |
|---|---|---|
| `rank` | int | Greedy pick order. 1 adds the most coverage. |
| `covers_share` | 0–1 | Share of likely collector routes that pass this point |
| `road_name` | string | Road name. Mock names look like "Road towards Vilnius (mock)". |
| `road_class` | `motorway` \| `trunk` \| `primary` \| `secondary` \| `tertiary` \| `unclassified` \| `track` | OSM road class. `*_link` maps to its parent; `residential`, `living_street` and `service` map to `unclassified`. |
| `method` | `"route_hitting"` \| `"min_cut"` \| null | How the point was found. `null` for the mock. See "Real routing" below. |
| `ring_km` | number \| null | `min_cut` only: radius (km) of the ring the cut separates the zone from (the narrowest of 2, 4, 6, 8, 10, 12, 15 km). `null` otherwise. |
| `feasible` | bool \| null | A crew is assigned to this checkpoint **and** gets there before the fastest collector could pass it (crew ETA < collector ETA to this point). `false` = no crew left for it, or the crew is too late. Show infeasible checkpoints greyed out. |

`kpi`:

| Field | Type | Meaning |
|---|---|---|
| `crew_eta_min` | number | ETA of the `to_cargo` crew to the target |
| `collector_eta_min` | number | Same as the top-level `collector_eta_min` |
| `margin_min` | number | `collector_eta_min − crew_eta_min`. **A value above 0 means the crew arrives first.** |
| `checkpoints_coverage` | 0–1 | Share of collector routes that pass at least one checkpoint (union, not a sum) |
| `feasible_checkpoints` | int \| null | Number of checkpoints with `feasible: true` |
| `checkpoints_leak_share` | 0–1 \| null | **Leak test, strict.** The checkpoint nodes are removed from the road graph and collectors re-route: the share of route weight that still reaches the zone. 0 = complete cut; 1 = every collector has a way around. `null` for the mock. Show it next to the coverage. |
| `leak_share_fast` | 0–1 \| null | Leak test, **fast detours only**: the share of route weight whose re-route adds less than `routing.leak_detour_min` (10) minutes. These are the collectors who get around the checkpoints without losing time. `null` for the mock. |
| `median_detour_added_min` | number \| null | Weighted median of the minutes a leaking collector's re-route adds. `null` for the mock or when nothing leaks. |

> **Two presentations (UI and pitch).** Before any radar contact, the zone is hundreds of km² and no handful of checkpoints closes it: present those checkpoints as **"likely approaches"** (where collectors most likely drive in), with `covers_share`, and **do not show any leak number**. After `/assimilate` the zone is a few km²: present the checkpoints as a **"seal"** and show the leak and feasibility KPIs below.
>
> **How to show the leak (post-radar zone only):** lead with `leak_share_fast` ("X % of collectors can get around the checkpoints without losing time") and `median_detour_added_min` ("the others lose N min"). Show the strict `checkpoints_leak_share` as a small print ("any detour: Y %"). A detour of more than 10 minutes gives the crew at the cargo that much more time.

### Real routing (`ROUTING_BACKEND=osm`)

Same response shape; the values come from the OSM road graph (`scripts/build_road_graph.py`; forest and farm tracks included).

- **Snapping.** The target snaps to the nearest road node. The walk leg is the straight line from that node, at 4 km/h. `access_type` is `offroad` when the walk is over 500 m, or over 300 m when the target is in CORINE forest or wetland; `track` when the nearest road is a track, service or unclassified road; otherwise `road`.
- **ETAs.** One Dijkstra on the reversed graph from the target gives every crew's and collector's drive time. `eta_min = dispatch_min + drive_min + walk_min`. Collectors have no dispatch delay. A crew that starts off the graph drives the straight gap to the nearest node at 20 km/h.
- **Road graph.** Clipped to Lithuania (+100 m). Roads in Belarus are not in it, and edges crossing the border are dropped.
- **Checkpoints, `method: "route_hitting"`.** Up to 30 nodes inside the zone (target contour + 300 m) are sampled by forecast probability. Shortest paths come from the collector origins (weight 3) and from ring nodes on tertiary-or-bigger roads 15–30 km out (weight 1). Origins must be at least `origin_min_km` (10) from the zone; a closer town is replaced by the tertiary-or-bigger road node 10–13 km out in its direction. Path nodes outside the zone, within 3 km of it and **not in a built-up area**: by default within `routing.urban_buffer_m` (200 m) of a CORINE urban cell (`routing.urban_source: corine`, the land-cover raster of `LANDCOVER_BACKEND=corine`). Fallback `urban_source: osm`, or no raster: within 50 m of OSM `landuse=commercial/industrial`, `landuse=residential` of at least 0.2 km², or `place=city/town` polygons are candidates. Greedy max coverage picks them, **preferring** nodes on tertiary-or-bigger roads or where a road meets a track (other nodes score × 0.5). Ties go to the bigger road, then the point nearer the zone. `covers_share` is the true marginal share.
- **Checkpoints, `method: "min_cut"`.** When the zone is at most 40 km², the exact minimum node cut between the zone and a ring around it is computed for each ring radius 2, 4, 6, 8, 10, 12 and 15 km (drivable roads in Lithuania, no slip roads). The smallest cut wins, ties going to the smaller radius (`ring_km`). If it needs at most `n_checkpoints` nodes, those are returned instead of route-hitting, with `covers_share` summing to 1. A cut node can have `covers_share` 0: no sampled collector route used it, but the cut needs it.
- **Slip roads.** `*_link` roads and motorway segments with neither name nor road number are never checkpoints; a checkpoint snaps to the main road at the junction, and `road_name`/`road_class` come from the main road.
- **Feasibility.** Crews are assigned as before (fastest to the cargo, the others to checkpoints in rank order). A checkpoint is `feasible` when its crew's ETA beats the fastest collector's ETA to that point (collectors: no dispatch delay). If not, the checkpoint moves to the first point further along the collector routes through it (toward the zone, so collectors arrive later) that the same crew reaches in time; coverage and leak are then recomputed for the final set.
- **Demo tip.** For the 2025-10-04 Rūdninkai contact, the 0.8 zone (9 km²) needs a 6-node cut at every ring radius (the zone's own six road entries; `ring_km: 2`). Send `n_checkpoints: 6` to get a sealed zone (leak 0). With the default 3, route-hitting covers ~95 % of routes but almost every collector has a detour of under a minute through the forest tracks (leak ≈ 1.0). With the four synthetic crews, no checkpoint is `feasible`: the crews are 30–60 min away and the collectors 15–35 min.
- **Fallback.** Without a graph, or if a computation fails, the mock answers and `meta.source` is `"mock"`.

## `POST /backtrack`

Finds likely launch areas for a cargo find.

**Request**

| Field | Type | Default | Meaning |
|---|---|---|---|
| `find.lat`, `.lon` | number | required | Find position, inside the AOI |
| `find.time` | datetime with offset | required | Find or landing time. Selects the night's wind. |
| `n_particles` | int, 100–20000 | 1000 | Number of back-trajectories |
| `seed` | int ≥ 0 | derived from the find | |

**Response**

| Field | Type | Meaning |
|---|---|---|
| `find` | object | Echo of the request find |
| `launch_contours` | FeatureCollection | Same contour schema as `/simulate` (`level`, `area_km2`). Mostly inside Belarus. |
| `launch_points` | FeatureCollection of Point | Launch-point sample, at most 2000. Properties: `id`, `weight`, `launched_at` (UTC), `flight_duration_min`. |
| `top_hotspots[]` | `{rank, lat, lon, share, radius_km}` | Top 3 launch areas. `share` is the share of launch points within `radius_km` (8). |
| `share_in_belarus` | 0–1 | Share of launch points inside Belarus |
| `meta` | Meta | |

## `GET /finds`

Historical finds in Lithuania and Latvia as a map overlay, read from `data/history/finds.csv`.

**Query parameters** (both optional)

| Param | Type | Meaning |
|---|---|---|
| `night` | date | Only finds with this `night_of` |
| `type` | string | Only finds of this type, case-insensitive: `balloon`, `drone`, `cache`, `pickup` or `unknown` |

**Response:** a GeoJSON FeatureCollection with an extra `meta` member, so it can be used as a map source directly. Feature `id` is `event_id`.

`features[].geometry` is a Point, or **`null`** when:

- the municipality is empty (for example `precision: "none"`, or a village with no municipality given), or
- the municipality is unknown to the geocoder.

Filter those out before adding the source, and list them separately (for example in a side panel).

`features[].properties`:

| Field | Type | Meaning |
|---|---|---|
| `event_id` | string | Dataset id |
| `type` | `"balloon"` \| `"drone"` \| `"cache"` \| `"pickup"` \| `"unknown"` | `balloon`/`drone`: a landing. `cache`: a stash, **not** a landing point. `pickup`: collectors caught at a landing. `unknown`: balloon or drone not stated. |
| `country` | `"LT"` \| `"LV"` | Country of the find |
| `night_of` | date \| null | Evening date of the night. `null` when unknown. |
| `report_date` | date \| null | Date of the source report |
| `time_local` | string \| null | Free text as reported, for example `"23:45"`, `"22:00-02:00"`, `"night"` |
| `municipality` | string \| null | As in the dataset. Can list several, separated by `" / "`. |
| `municipalities` | string[] | `municipality` split on `" / "`. Several entries for `district-set`, empty when there is no municipality. |
| `place` | string \| null | Village or street as reported |
| `count` | int \| null | Number of balloons, or of boxes for a `cache` (`~12` in the CSV becomes 12) |
| `packs` | int \| null | Number of cigarette packs |
| `found_by` | string \| null | Who found it, as reported |
| `precision` | `"point"` \| `"village"` \| `"district"` \| `"district-set"` \| `"none"` | `point`: exact spot. `village`. `district`: one municipality. `district-set`: several municipalities, split not given. `none`: location not stated. |
| `terrain` | string \| null | |
| `source_url` | string \| null | News or official source |
| `notes` | string \| null | Free-text notes from the dataset |
| `geocoded` | bool | **`false` = the point is a mock**, not the real place: the municipality centroid plus a jitter of up to 7 km, or for `district-set` the centroid of the union of the municipalities. Draw it as approximate, for example as a hollow marker. |
| `in_aoi` | bool | The position is inside the area of interest. `false` when `geometry` is null. Example: E39 (Klaipėda district) is located but `in_aoi: false`. |

## `POST /validate`

Scores a simulation against the finds of the same night (`night_of`).

> **For the UI and the pitch, show `scored` and `district_lift`.** The top-level hit-rate fields are **legacy**: they treat every find of the night as a point, including caches, pickups, drones and multi-municipality reports. They are kept only for compatibility.

**Request**

| Field | Type | Default | Meaning |
|---|---|---|---|
| `simulation_id` | string | required | From `/simulate` or `/assimilate` |
| `types` | array of `balloon` \| `drone` \| `cache` \| `pickup` \| `unknown` | all types | Filters **only the legacy fields**. It does not change `scored` or `district_lift`. |

**Response: `scored`** (use this)

Hit rates on finds that are real landing points with usable precision. A find is used only if all of these hold:

- `type` is `balloon`
- `country` is `LT`
- `precision` is `point`, `village` or `district`
- it has a geometry, and `in_aoi` is true

| Field | Type | Meaning |
|---|---|---|
| `scored.n_finds` | int | Number of finds used (the length of `finds_used`) |
| `scored.hit_rate_top20` | 0–1 \| null | Share of the used finds inside the 20 most likely 2 × 2 km sectors. `null` when `n_finds` is 0. |
| `scored.hit_rate_top50` | 0–1 \| null | The same for the top 50 sectors |
| `scored.baseline_single_trajectory_top20` | 0–1 \| null | The same metric for one deterministic trajectory: a disc of equal area (20 sectors) around its landing point. The ensemble should beat it. |
| `scored.baseline_single_trajectory_top50` | 0–1 \| null | The same, 50 sectors |
| `scored.finds_used` | string[] | `event_id`s of the finds used, in dataset order |

**Response: `district_lift`** (use this)

District-precision reports are scored against the area of their municipalities, without pretending they are points. One entry per `balloon` find with precision `district` or `district-set` whose municipalities are known and overlap the reference area.

| Field | Type | Meaning |
|---|---|---|
| `district_lift.n_entries` | int | Number of entries in `finds[]` |
| `district_lift.share_lift_gt1` | 0–1 \| null | Share of entries with `lift > 1`. `null` when there are no entries. |
| `district_lift.median_lift` | number \| null | Median of `finds[].lift`. `null` when there are no entries. |
| `district_lift.mean_lift` | number \| null | Mean of `finds[].lift`. `null` when there are no entries. One large lift can dominate it. |
| `district_lift.finds[].event_id` | string | |
| `district_lift.finds[].municipalities` | string[] | As in `/finds` |
| `district_lift.finds[].p_mass` | 0–1 | Forecast landing probability inside the union of the municipalities |
| `district_lift.finds[].area_share` | 0–1 | The area of that union as a share of the **reference area**: Lithuania inside the AOI |
| `district_lift.finds[].lift` | number ≥ 0 | `p_mass / area_share`. Above 1, the forecast concentrates on those municipalities more than a uniform guess over Lithuania would. Below 1, less. |

> **How to present it (UI and pitch):** say "lift > 1 in X of N municipalities", with X = `share_lift_gt1 × n_entries` and N = `n_entries`, and quote **`median_lift`, not `mean_lift`**. The mean is kept for compatibility, but a single municipality with a large lift can dominate it. Each entry is one find, which may cover a set of municipalities.

Municipality areas are mock discs around each centroid for now (`TODO(real)`: GISCO/OSM polygons), so `area_share` is approximate.

**Response: legacy fields** (kept for compatibility; all types, or `types`, as points)

| Field | Type | Meaning |
|---|---|---|
| `simulation_id` | string | Echo |
| `night` | date | Night of the simulation |
| `n_finds` | int | Finds with `night_of` equal to `night` (and of `types`, if given) |
| `n_located` | int | Of those, finds with a position. This is the denominator of the legacy rates. |
| `sector_km2` | number | Area of one sector (2 km × 2 km = 4). It also applies to `scored`. |
| `hit_rate_top20` | 0–1 \| null | Share of located finds inside the 20 most likely sectors. `null` when `n_located` is 0. |
| `hit_rate_top50` | 0–1 \| null | The same for the top 50 sectors |
| `baseline_single_trajectory` | `{hit_rate_top20, hit_rate_top50}` | Single-trajectory baseline for the legacy rates |
| `finds[]` | `{event_id, geocoded, sector_rank, in_top20, in_top50}` | Per find. `sector_rank` is 1 for the most likely sector, and `null` when the find is not located or falls where the probability is 0. |
| `meta` | Meta | `source` is `"mock"` while geocoding is mocked |

Each find event counts once, whatever its balloon count. While both the simulation and the geocoding are mock, the numbers mean nothing; only the shape is final.

## `GET /layers/landcover`

Configuration for the land-cover map layer.

| Field | Type | Meaning |
|---|---|---|
| `type` | `"wms"` \| `"xyz"` \| `"geojson"` | Layer kind. A MapLibre raster source handles both `wms` (with `{bbox-epsg-3857}`) and `xyz`. |
| `url` | string | Mock: placeholder (`https://example.invalid/TODO-real-corine-wms`). Real: absolute XYZ template based on the request host. |
| `layers` | string \| null | WMS layer name(s) |
| `attribution` | string | Always show it. Real CLC: "© European Union, Copernicus Land Monitoring Service, CORINE Land Cover 2018". WorldCover derivatives identify ESA WorldCover instead. |
| `legend[]` | `{class, label, color, clc_codes}` | One entry per class. `class` values are the same keys as `landcover_summary`. |
| `opacity` | 0–1 | Suggested layer opacity |
| `placeholder` | bool | **When true, do not add the raster source.** Show only the legend and the "land cover" toggle. |
| `source_dataset` | `"CLC2018"` \| `"CLC2018_Zenodo"` \| `"CLC2018_AquaINFRA"` \| `"ESA_WorldCover_2021"` \| null | Optional; null for the mock. Mirror-qualified IDs distinguish Zenodo status-layer data from AquaINFRA accounting-layer data. |
| `resolution_m` | number \| null | Optional native classified-raster pixel size; 100 m for CLC2018. |
| `alternatives` | array \| null | Optional `{type: "wms", url, layers}` entries. Public EEA CLC2018 WMS requires internet and has its own palette. |
| `meta` | Meta | |

Legend: `forest` `#2E7D32`, `agricultural` `#E6C84F`, `wetland` `#5DADE2`, `urban` `#C0392B`, `water` `#1F5FBF`, `other` `#9E9E9E`. Forest includes CLC 324.

With `LANDCOVER_BACKEND=corine`, the layer is `xyz`, `placeholder: false`, and
`meta.source: "model"` when a valid local raster is loaded. Missing or unreadable
data selects the mock, reports `meta.source: "mock"`, and serves a placeholder.
Both `/simulate` and `/assimilate` use raster area shares inside the 0.8 contour;
nodata is excluded and boundary cells are weighted by intersection area.
No-valid-data polygons fall back to the mock and report `meta.source: "mock"`.
The simulation model's existing provenance still applies when its output is mocked.

## `GET /tiles/landcover/{z}/{x}/{y}.png`

Offline XYZ raster tiles, 256×256 RGBA PNG, nearest-neighbour classes, zoom 7–14.
Nodata and areas outside coverage are transparent. A missing raster or mock backend
returns a transparent tile. Invalid zoom or XYZ coordinates return 422.
Tiles are binary and do not carry a JSON `meta` object.

## `GET /landcover/point?lat=&lon=`

Debug lookup with validated EPSG:4326 coordinates.

| Field | Type | Meaning |
|---|---|---|
| `lat`, `lon` | number | Requested latitude and longitude |
| `class` | six-class name \| null | Real class, mock class, or null for real raster nodata |
| `clc_code` | integer \| null | Optional native CLC code when available; the six-class raster does not retain it |
| `source_dataset` | dataset ID above \| null | null for the mock |
| `data_available` | bool | True only for a valid real-raster pixel; false for mock or nodata |

This debug response does not carry `meta`; `source_dataset` and `data_available`
identify its provenance.

---

## How to draw each layer (MapLibre)

| Layer | Source | Suggested style |
|---|---|---|
| Heatmap | `heatmap` (geojson) | `heatmap` layer with `heatmap-weight: ["get", "intensity"]`. Points sit on a regular grid, so use a radius about the size of one cell at zoom 9–11. Fade out above zoom 12 in favour of the contours. |
| Contours | `contours` | `fill` with a low opacity plus a `line` layer, coloured by `level`: 0.5 dark, 0.8 medium (the "search zone"), 0.95 light or dashed. Draw 0.95 first so 0.5 ends up on top. Label it with `area_km2`. Can be a MultiPolygon. |
| Particles | `particles` | Optional debug layer: `circle` with radius 1–2 px. Size or opacity can follow `weight`. |
| Airport | `scenarios.airport` | Marker plus a 10 km circle. Show `stats.airport_risk.probability` as a percentage. |
| Radar contact | your own point from `observation` | Marker plus a σ circle (`sigma_km`). Show the "synthetic" label. |
| Routes | `routes` or `route_segments` | `routes`: one line per crew. `to_cargo` solid and thick, `to_checkpoint` thin, coloured by `checkpoint_rank`. Label with `eta_min`. To style driving and walking differently, draw `route_segments` instead, with `walk` dotted. |
| Target | `target` | Prominent marker. Icon by `access_type`. |
| Checkpoints | `checkpoints` | Symbol with the `rank` number. Tooltip shows `road_name` and `covers_share` as a percentage. Show `kpi.checkpoints_leak_share` (when not null) as "X % of collectors can still get around". |
| Land cover | `/layers/landcover` | Raster under the vector layers at `opacity`. Skip it while `placeholder: true`. Legend from `legend`. |
| Finds | `/finds` | `circle` layer, skipping null geometries. Hollow or semi-transparent while `geocoded: false`. Size by `count`, colour by `type`. A `district-set` point is a rough centre of several municipalities: draw it larger and fainter. |
| Backtrack | `launch_contours`, `top_hotspots` | Same contour style in another hue. Hotspot markers with `share` and a `radius_km` circle. |

KPI panel: `before_after` (search area before and after), `kpi.crew_eta_min` vs `kpi.collector_eta_min` (show `margin_min`, green when above 0), `kpi.checkpoints_coverage`, `stats.airport_risk`.

## Compatibility rules

- From revision 2 (below) on, contract changes are **additive only**: new optional fields, new endpoints, new error codes. No field is renamed, removed or retyped, and no field changes meaning.
- The frontend must ignore unknown fields.
- A breaking change would mean `/api/v2`.

## Changelog

| Date | Version | Change |
|---|---|---|
| 2026-11-28 | 1.0 rev 1 | First v1 contract: `/health`, `/scenarios`, `/simulate`, `/assimilate`, `/plan`, `/backtrack`, `/layers/landcover`. Replaces the earlier unversioned `/api` mock (`/forecast`, `/observe`, `/patrols`, …), which was removed. |
| 2026-11-28 | 1.0 rev 2 | **Changed meaning (before freeze):** `stats.share_outside_lithuania` now excludes Belarus and counts only other countries (LV, PL, RU). |
| 2026-11-28 | 1.0 rev 2 | Added `stats.share_in_lithuania`. With `share_back_to_belarus` and `share_outside_lithuania`, the three shares sum to 1. |
| 2026-11-28 | 1.0 rev 2 | **Changed behaviour (before freeze):** `/plan` routes. Only the fastest crew goes to the target; the others go to checkpoints in rank order. Added `routes[].properties.role` (`to_cargo` \| `to_checkpoint`) and `checkpoint_rank` (null for `to_cargo`). `is_assigned` stays true for the `to_cargo` crew. |
| 2026-11-28 | 1.0 rev 2 | Added `/plan` `route_segments`: routes split into `drive` and `walk` legs (`crew_id`, `mode`, `minutes`). `routes` is unchanged apart from the row above. |
| 2026-11-28 | 1.0 rev 2 | Added `GET /finds` (`night`, `type` filters; mock geocoding, `geocoded: false`) and `POST /validate` (`hit_rate_top20`, `hit_rate_top50`, `baseline_single_trajectory`). New error `503 finds_dataset_invalid`. |
| 2026-11-28 | 1.0 rev 2 | Examples regenerated with `n_particles: 200` (server default unchanged) and demo night labels in `/scenarios` filled in. **Contract frozen from here: additive changes only.** |
| 2026-11-28 | 1.0 rev 3 | Additive, `/finds` properties for the final finds dataset: added `country` (`LT` \| `LV`), `report_date`, `time_local`, `found_by`, `notes` and `municipalities` (array). `type` and `precision` are now enums (`balloon` \| `drone` \| `cache` \| `pickup` \| `unknown`; `point` \| `village` \| `district` \| `district-set` \| `none`), a narrowing of the earlier free strings, and `type` is no longer null. Geometry is `null` for an empty municipality or `precision: "none"`. `district-set` finds sit at the centroid of the union of their municipalities. The mock geocoder now knows the Latvian municipalities Augšdaugava, Krāslava, Daugavpils and Ludza. Invalid enum values in the CSV return `503 finds_dataset_invalid`. |
| 2026-11-28 | 1.0 rev 4 | Additive. `/validate`: new `scored` block (balloon, LT, precision point/village/district, located, in the AOI) and new `district_lift` block (`p_mass`, `area_share`, `lift` per district or district-set balloon find, plus `mean_lift`). New optional request field `types`, which filters only the legacy fields; leaving it out keeps the old behaviour. The existing top-level fields are unchanged and now documented as legacy: **the UI and the pitch should show `scored` and `district_lift`**. `/finds`: new property `in_aoi`. |
| 2026-11-28 | 1.0 rev 5 | Additive. `/validate` `district_lift`: new `n_entries`, `share_lift_gt1` and `median_lift`. `mean_lift` is unchanged. The UI and the pitch should show "lift > 1 in X of N municipalities" and the median, not the mean. |
| 2026-11-28 | 1.0 rev 6 | Additive. `ROUTING_BACKEND=osm` (real road routing). New optional `checkpoints[].properties.method` (`route_hitting` \| `min_cut`; null for the mock) and `kpi.checkpoints_leak_share` (null for the mock). `/health` `routing_backend` can be `"osm"`. `checkpoints` is documented as **up to** `n_checkpoints` (the real backend can return fewer). Mock responses unchanged apart from the two new null fields. |
| 2026-11-28 | 1.0 rev 7 | Additive. `/plan` `kpi`: new `leak_share_fast` (re-routes adding < 10 min) and `median_detour_added_min`; `checkpoints_leak_share` stays as the strict version. `/scenarios` `nights[].demo_observation`: synthetic radar contact for the demo (2025-10-04: Rūdninkai forest, Šalčininkai district). Behaviour, `ROUTING_BACKEND=osm`: road graph clipped to Lithuania; route-hitting skips built-up areas, keeps collector origins ≥ 10 km from the zone and prefers tertiary+ roads and road→track junctions. Mock: a radar contact > 3σ from every simulated track is treated as a balloon about to land (the zone forms at the contact), and the airport crossing is recomputed after assimilation. |
| 2026-11-28 | 1.0 rev 7.1 | No schema change. `ROUTING_BACKEND=osm` built-up rule refined: a node is built-up within 50 m of a commercial/industrial polygon or a residential polygon of at least 0.2 km² (41 % of nodes instead of 56 %, and city arterials now count). Documented the min-cut demo settings for 2025-10-04. |
| 2026-11-28 | 1.0 rev 8 | Additive. `LANDCOVER_BACKEND=corine`: offline CLC2018 raster, area-weighted summaries, and mock fallback. `/health` accepts `corine`. `/layers/landcover` adds optional `source_dataset`, `resolution_m`, `alternatives`; real data uses an absolute XYZ template. Dataset IDs identify the mirror: `CLC2018_Zenodo` (checksum-verified status layer) or `CLC2018_AquaINFRA` (accounting layer read by AOI window); generic `CLC2018` and `ESA_WorldCover_2021` are also supported. New PNG tile and point-lookup endpoints. Shared six-class palette updated as requested; CLC 324 belongs to forest. Mock remains default, and new optional layer fields are null in mock examples. No routing behavior changes. |
| 2026-11-28 | 1.0 rev 8.1 | No schema change. `ROUTING_BACKEND=osm`: the checkpoint built-up filter uses the CORINE raster (urban class within 200 m; `routing.urban_source: corine`, default), with the OSM polygons as fallback (`urban_source: osm`). Target `access_type` is `offroad` for a CORINE forest/wetland target with a walk over 300 m. |
| 2026-11-28 | 1.0 rev 9 | Additive. `/plan` checkpoints: new optional `ring_km` (min-cut ring radius) and `feasible` (crew beats the fastest collector); `kpi.feasible_checkpoints`. Behaviour, `ROUTING_BACKEND=osm`: min-cut searches the narrowest ring (2–15 km); slip roads (`*_link`, unnamed motorway) are never checkpoints; infeasible checkpoints move further along the collector routes when the crew can make it there. UI guidance: pre-radar checkpoints are "likely approaches" (no leak shown), post-radar checkpoints are a "seal" (show `leak_share_fast`). The mock sets `feasible` from its own routes and leaves `ring_km` null. |
