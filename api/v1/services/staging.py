"""Deterministic reach-window staging from unassimilated forecast particles."""

import hashlib

import numpy as np
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree

from api.v1.services import geo
from api.v1.services.routing import Place
from core.borders import inside_lithuania
from core.config import load_params


def _base(crew):
    base = getattr(crew, "base", None)
    return (base.lon, base.lat) if base is not None else (crew.lon, crew.lat)


def stage_details(service, graph, particles, crews, reach_min=None, simulation_id=None):
    reach_min = float(reach_min or load_params()["routing"].get("staging_reach_min", 20))
    identity = [
        (
            c.id,
            c.lon,
            c.lat,
            _base(c),
            getattr(c, "agency", "VSAT"),
            getattr(c, "stage_radius_km", 40),
        )
        for c in crews
    ]
    key = hashlib.sha256(
        particles.lon.tobytes()
        + particles.lat.tobytes()
        + particles.weight.tobytes()
        + repr((simulation_id, identity, reach_min)).encode()
    ).hexdigest()
    with service._lock:
        hit = service._staging_cache.get(key)
    if hit is None:
        hit = _choose(graph, particles, crews, reach_min)
        with service._lock:
            service._staging_cache[key] = hit
            while len(service._staging_cache) > 16:
                service._staging_cache.popitem(last=False)
    nodes, omitted, stats = hit
    positions = [
        Place(float(graph.lon[n]), float(graph.lat[n]), id=c.id, name=getattr(c, "name", ""))
        for c, n in zip(crews, nodes, strict=True)
    ]
    warnings = (
        [f"Forecast staging excludes {omitted:.2%} non-routable/non-LT forecast mass"]
        if omitted > 1e-9
        else []
    )
    return positions, warnings, stats


def choose_positions(service, graph, particles, crews):
    positions, warnings, _ = stage_details(service, graph, particles, crews)
    return positions, warnings


def _choose(graph, particles, crews, reach_min):
    from api.v1.errors import ApiError

    weights, nodes = [], []
    valid = inside_lithuania(particles.lon, particles.lat)
    for lon, lat, weight in zip(
        particles.lon[valid], particles.lat[valid], particles.weight[valid]
    ):
        try:
            node, _ = graph.snap_visible(float(lon), float(lat))
        except ApiError:
            continue
        nodes.append(node)
        weights.append(float(weight))
    if not nodes:
        raise ApiError(422, "staging_unavailable", "Forecast has no routable LT landing mass")
    targets, inverse = np.unique(nodes, return_inverse=True)
    mass = np.bincount(inverse, weights=weights)
    omitted = max(0.0, 1.0 - float(mass.sum()))
    mass /= mass.sum()
    eligible = graph.in_lithuania & ~graph.has_link & (graph.node_rank >= 4)
    bases, options = [], []
    for crew in crews:
        lon, lat = _base(crew)
        x, y = geo.xy(lon, lat)
        radius = float(getattr(crew, "stage_radius_km", 40)) * 1000
        distances = np.hypot(graph.x - float(x), graph.y - float(y))
        allowed = eligible & (distances <= radius + 1e-6)
        if getattr(crew, "agency", "VSAT") == "VSAT":
            allowed &= ~graph.urban
        opts = np.flatnonzero(allowed)
        if not len(opts):
            raise ApiError(422, "staging_unavailable", f"No admissible staging road for {crew.id}")
        bases.append((lon, lat, radius))
        options.append(opts)
    # Rank nodes by distance to forecast road snaps; retain a base-near node for every crew.
    tree = cKDTree(np.column_stack([graph.x[targets], graph.y[targets]]))
    all_options = np.unique(np.concatenate(options))
    d, nearest = tree.query(np.column_stack([graph.x[all_options], graph.y[all_options]]))
    scores = mass[nearest] / (1 + d / 10000)
    budget = max(len(crews) * 12, int(load_params()["routing"].get("staging_max_candidates", 256)))
    ordered = all_options[np.lexsort((all_options, -scores))[:budget]]
    required = [
        int(
            opts[
                np.argmin(
                    np.hypot(
                        graph.x[opts] - geo.xy(lon, lat)[0], graph.y[opts] - geo.xy(lon, lat)[1]
                    )
                )
            ]
        )
        for opts, (lon, lat, _) in zip(options, bases, strict=True)
    ]
    candidates = np.unique(np.concatenate([ordered, required]))
    distinct = {}
    for node in candidates:
        distinct.setdefault(tuple(geo.point_coords(graph.lon[node], graph.lat[node])), int(node))
    candidates = np.array(list(distinct.values()), dtype=int)
    costs = np.empty((len(candidates), len(targets)))
    for start in range(0, len(candidates), 8):
        stop = min(start + 8, len(candidates))
        costs[start:stop] = dijkstra(graph.csr, indices=candidates[start:stop])[:, targets] / 60
    station_nodes = [graph.snap_visible(c.lon, c.lat)[0] for c in crews]
    station_costs = dijkstra(graph.csr, indices=station_nodes)[:, targets] / 60
    station_best = station_costs.min(axis=0)
    chosen = []
    best = np.full(len(targets), np.inf)
    for opts in options:
        allowed = [int(i) for i in np.flatnonzero(np.isin(candidates, opts)) if i not in chosen]
        if not allowed:
            raise ApiError(422, "staging_unavailable", "Not enough distinct staging roads")
        selected = min(
            allowed,
            key=lambda i: (
                -float(mass[np.minimum(best, costs[i]) <= reach_min].sum()),
                float(
                    mass
                    @ np.minimum(
                        np.nan_to_num(best, posinf=1e6), np.nan_to_num(costs[i], posinf=1e6)
                    )
                ),
                int(candidates[i]),
            ),
        )
        chosen.append(selected)
        best = np.minimum(best, costs[selected])
    for crew_index, opts in enumerate(options):
        others = [i for j, i in enumerate(chosen) if j != crew_index]
        baseline = costs[others].min(axis=0) if others else np.full(len(targets), np.inf)
        allowed = [int(i) for i in np.flatnonzero(np.isin(candidates, opts)) if i not in others]
        chosen[crew_index] = min(
            allowed,
            key=lambda i: (
                -float(mass[np.minimum(baseline, costs[i]) <= reach_min].sum()),
                int(candidates[i]),
            ),
        )
    best = costs[chosen].min(axis=0)
    details = []
    for crew, selected, (lon, lat, _) in zip(crews, chosen, bases, strict=True):
        n = int(candidates[selected])
        x, y = geo.xy(lon, lat)
        base_node, _ = graph.snap_visible(lon, lat)
        drive = float(dijkstra(graph.csr, indices=base_node)[n] / 60)
        others = [chosen[j] for j in range(len(chosen)) if j != len(details)]
        without = costs[others].min(axis=0) if others else np.full(len(targets), np.inf)
        marginal_share = float(mass[(best <= reach_min) & (without > reach_min)].sum())
        details.append(
            {
                "crew_id": crew.id,
                "lat": float(graph.lat[n]),
                "lon": float(graph.lon[n]),
                "from_base_km": float(np.hypot(graph.x[n] - x, graph.y[n] - y) / 1000),
                "drive_from_base_min": drive if np.isfinite(drive) else None,
                "marginal_share": marginal_share,
            }
        )
    stats = {
        "positions": details,
        "coverage_reach_stations": float(mass[station_best <= reach_min].sum()),
        "coverage_reach_forecast": float(mass[best <= reach_min].sum()),
        "mean_eta_min_stations": float(
            mass[np.isfinite(station_best)] @ station_best[np.isfinite(station_best)]
        ),
        "mean_eta_min_forecast": float(mass[np.isfinite(best)] @ best[np.isfinite(best)]),
        "reach_min": reach_min,
    }
    return tuple(int(candidates[i]) for i in chosen), omitted, stats
