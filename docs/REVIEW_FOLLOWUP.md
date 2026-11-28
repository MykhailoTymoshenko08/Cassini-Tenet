# Routing and land-cover review follow-up

All requested fixes are implemented on `fix/review-findings`, based on `1ca842f`. Contracts are reader-additive: no removed fields, changed types, narrowed enums, or newly required fields against that baseline. The three land-cover additions are now optional. Rev 3 wording changed only in documentation. Full changelog: CONTRACTS.md rev 9.1–9.14.

## Validation

- Existing assets: `CASINNI_PARAMS=/path/to/local-params.yaml uv run pytest -q -rs` — **91 passed**, no skips, **52.29 s**.
- Missing assets: same command with paths pointing to missing files — **88 passed, 3 skipped**, **16.45 s**. Skips: real graph integration, real raster points, real CORINE urban-mask checks.
- `uv run ruff check .` and `git diff --check` pass.
- `uv run python scripts/export_contracts.py` regenerated OpenAPI, TypeScript and examples. Second export changes only timestamps; all 11 response examples validate. All 179 distinct schema field names occur in CONTRACTS.md.
- Original API review script passes its behavior checks. Original coverage/startup/nodata reproductions pass after adapting direct calls to the documented request boundaries and per-result provenance. Permanent regression tests cover every fix, including 100%-versus-50% parallel-road overcredit, staffed subsets, forbidden links, exact contour distance, cross-border resnapping/mock geometry, no-checkpoint error, blocked loader, nodata stability, metadata, attribution and prior-only p-median staging.
- Independent diff review found no remaining material issues. Extra checks matched 100 randomized protected-node cuts against a separate flow implementation and 5,000 urban-buffer queries against Shapely cell distances.
- Wheel build includes `core/resources/lithuania.geojson.gz` (363,902 bytes), the attributed exact offline border used by the graph builder.

## Rūdninkai, 2025-10-04

The forward model and radar/crews remain synthetic. The contact is far from the original prior, so pre-night forecast staging performs worse here. No margin is clamped or tuned to manufacture a win. Collector ETA below retains its existing meaning: fastest unblocked collector trip. Checkpoint detours are reported separately.

| Staging | Cargo ETA | Collector ETA | Margin | Checkpoints | Sealed | Needed / staffed | Strict / fast leak |
|---|---:|---:|---:|---:|---|---:|---:|
| stations | 46.2 min | 36.6 min | -9.6 min | 3 | false | 5 / 3 | 100.00% / 22.15% |
| forecast | 67.8 min | 36.6 min | -31.2 min | 3 | false | 5 / 3 | 100.00% / 22.15% |

Both modes select a 2 km band from the original 80% contour. Staffed checkpoints:

| Rank | Road | Longitude, latitude | Distance from contour |
|---|---|---|---:|
| 1 | unnamed unclassified road | 25.21794, 54.36976 | 0.764 km |
| 2 | unnamed unclassified road | 25.17973, 54.38715 | 0.175 km |
| 3 | unnamed unclassified road | 25.23173, 54.35367 | 1.251 km |

All are LT, outside the original contour, non-urban under exact CORINE-cell +200 m distance, and not incident to link roads. Marginal coverage sums to **96.39%**. Median added detour over leaking paths is **18.1 min**. Forecast staging excludes **5.75%** foreign/non-routable prior mass, disclosed in metadata.

## Cut size by ring radius

Radii measure distance from the original contour, not its centroid. The smallest cut wins; smaller radius breaks ties.

| Radius, km | 80% contour cut | 50% contour cut |
|---:|---:|---:|
| 2 | 5 | 3 |
| 4 | 5 | 3 |
| 6 | 5 | 3 |
| 8 | 5 | 3 |
| 10 | 5 | 3 |
| 12 | 5 | 3 |
| 15 | 5 | 3 |

The 80% zone needs five roadblocks, but four crews leave only three after cargo assignment. The 50% zone needs three. Returned KPIs always describe actual staffed nodes; hypothetical unstaffed nodes do not count.

## Timings

In-process ASGI API calls including serialization; these are not TCP/browser benchmarks. The cold call runs while background loading/warm-up is active and deliberately returns the labelled mock. Loading/warm-up took **35.46 s** while requests remained available.

| Call | Seconds |
|---|---:|
| plan_cold | 1.2379 |
| plan_stations_warm | 0.1092 |
| plan_stations_cached | 0.1806 |
| plan_forecast_warm | 0.1298 |
| plan_forecast_cached | 0.1155 |
| simulate | 2.3161 |
| assimilate | 0.6813 |
| backtrack | 0.0710 |
| validate | 0.0206 |

The controlled loader regression holds loading indefinitely and proves health/plan requests complete without releasing it. Background warm-up prepares default forecast staging, seven-radius cuts, and relevant reverse paths before readiness is published.

## Reproduce and inspect

```bash
CASINNI_PARAMS=/path/to/local-params.yaml uv run pytest -q -rs
CASINNI_PARAMS=/path/to/local-params.yaml uv run python scripts/review_demo_e2e.py --out out/review_fixes_run
uv run ruff check .
```

Point `routing.graph_path` and `landcover.path` at existing offline assets. Use a fresh output directory. No Overpass download or road-graph build was run. The original graph and other worktrees were not modified. A pixel-identical attributed COG copy was created in this worktree; its metadata includes `data via Zenodo mirror, doi:10.5281/zenodo.13933243`. New builds write that attribution too. Runtime layer attribution also upgrades old raster tags without rewriting files.

Local artifacts (git-ignored): `out/review_fixes_final/results.json`, `review_demo_e2e.geojson`, `review_demo_e2e.md`, full test logs and review reproduction outputs. Simulations, geocoding/municipality discs, model-based validation lifts, travel speeds, collector priors and helper timing remain mocks or assumptions as documented.
