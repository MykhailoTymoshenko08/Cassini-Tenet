"""Deterministic greedy road p-median staging from the unassimilated forecast.

All routable LT forecast particles retain their weights. Candidate facilities are
particle road snaps and adjacent junctions, reduced by forecast mass when the
configured candidate budget is exceeded; station snaps are retained too. This is
a discrete greedy approximation, not a claim of a globally optimal facility set.
"""

import hashlib

import numpy as np
from scipy.sparse.csgraph import dijkstra

from api.v1.services import geo
from api.v1.services.routing import Place
from core.borders import inside_lithuania
from core.config import load_params


def choose_positions(service, graph, particles, crews):
    key = hashlib.sha256(
        particles.lon.tobytes()
        + particles.lat.tobytes()
        + particles.weight.tobytes()
        + repr([(c.lon, c.lat) for c in crews]).encode()
    ).hexdigest()
    with service._lock:
        hit = service._staging_cache.get(key)
    if hit is None:
        hit = _choose(graph, particles, crews)
        with service._lock:
            service._staging_cache[key] = hit
            while len(service._staging_cache) > 16:
                service._staging_cache.popitem(last=False)
    nodes, omitted = hit
    positions = [
        Place(float(graph.lon[node]), float(graph.lat[node]), id=crew.id, name=crew.name)
        for crew, node in zip(crews, nodes, strict=True)
    ]
    warnings = (
        [f"Forecast staging excludes {omitted:.2%} non-routable/non-LT forecast mass"]
        if omitted > 1e-9
        else []
    )
    return positions, warnings


def _choose(graph, particles, crews):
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
    score = {}
    for node, probability in zip(targets, mass, strict=True):
        neighbors = [int(node), *graph.neighbors(int(node))]
        for candidate in neighbors:
            if graph.in_lithuania[candidate] and not graph.has_link[candidate]:
                score[candidate] = score.get(candidate, 0.0) + probability / len(neighbors)
    cfg = load_params()["routing"]
    budget = max(len(crews), cfg.get("staging_max_candidates", 256))
    candidates = sorted(score, key=lambda n: (-score[n], n))[:budget]
    for crew in crews:
        station, _ = graph.snap_visible(crew.lon, crew.lat)
        if station not in candidates and not graph.has_link[station]:
            candidates.append(station)
    # A distinct physical point per crew, including duplicate OSM coordinates.
    unique = {}
    for node in candidates:
        unique.setdefault(tuple(geo.point_coords(graph.lon[node], graph.lat[node])), node)
    candidates = list(unique.values())
    if len(candidates) < len(crews):
        raise ApiError(422, "staging_unavailable", "Not enough distinct candidate road points")
    costs = np.empty((len(candidates), targets.size))
    # Stream graph-wide distances in small batches; retain only target columns.
    for start in range(0, len(candidates), 8):
        stop = min(start + 8, len(candidates))
        costs[start:stop] = dijkstra(graph.csr, indices=candidates[start:stop])[:, targets] / 60
    best = np.full(targets.size, np.inf)
    remaining = set(range(len(candidates)))
    chosen = []
    for _ in crews:

        def objective(i, current=best):
            eta = np.minimum(current, costs[i])
            reachable = np.isfinite(eta)
            return (
                float(mass[~reachable].sum()),
                float(mass[reachable] @ eta[reachable]),
                candidates[i],
            )

        selected = min(remaining, key=objective)
        chosen.append(candidates[selected])
        best = np.minimum(best, costs[selected])
        remaining.remove(selected)
    return tuple(chosen), omitted
