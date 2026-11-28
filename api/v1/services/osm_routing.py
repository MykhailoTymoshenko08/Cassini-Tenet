"""OsmRoutingService: real road routing, ETAs and checkpoints on the OSM graph.

Selected with ROUTING_BACKEND=osm. The graph (scripts/build_road_graph.py) is loaded once,
lazily and thread-safe. If it is missing or a call fails, the service falls back to the mock
for that call (name -> "mock", so meta.source stays honest). It never raises to the API.

Shortest paths use scipy.sparse.csgraph.dijkstra (C) on a CSR matrix built at load:
- crew / collector ETAs: ONE Dijkstra from the target on the reversed graph (cached per
  target node), then every start reads its distance and path from that one run;
- checkpoints: forward Dijkstra from all collector origins at once.

Checkpoints ("route-hitting", docs/CONTRACTS.md):
1. zone = target contour + 300 m; inside nodes = graph nodes in it;
2. up to 30 target nodes sampled inside, weighted by forecast probability;
3. origins = collector towns (weight 3) + ring nodes 15-30 km out on tertiary+ roads (weight 1);
4. shortest path for each origin-target pair, weight = origin weight x target probability;
5. candidates = path nodes outside the zone, within 3 km of it, merged within 150 m;
6. greedy max coverage, k picks; leak test = share of weight that still reaches the zone
   with the chosen nodes removed.
Exact alternative for small zones: minimum node cut between the zone and the edge of a 5 km
band (networkx), used when it needs <= k nodes.
"""

from __future__ import annotations

import hashlib
import logging
import pickle
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Literal

import networkx as nx
import numpy as np
import shapely
from scipy.ndimage import binary_dilation
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import breadth_first_order, dijkstra, maximum_flow
from scipy.spatial import cKDTree
from shapely.geometry.base import BaseGeometry

from api.v1.services import geo
from api.v1.services.routing import (
    Checkpoint,
    CheckpointPlan,
    MockRoutingService,
    Place,
    Route,
    RouteTarget,
)
from core.config import ROOT, load_params

log = logging.getLogger(__name__)

# road class rank (higher = bigger road); *_link share the parent's rank
RANK = {
    "motorway": 8, "trunk": 7, "primary": 6, "secondary": 5, "tertiary": 4,
    "unclassified": 3, "residential": 3, "living_street": 2, "service": 1, "track": 0,
}  # fmt: skip
# OSM highway -> contract road_class enum (motorway..tertiary, unclassified, track)
SCHEMA_CLASS = {
    "motorway": "motorway", "trunk": "trunk", "primary": "primary", "secondary": "secondary",
    "tertiary": "tertiary", "unclassified": "unclassified", "residential": "unclassified",
    "living_street": "unclassified", "service": "unclassified", "track": "track",
}  # fmt: skip
MIN_EDGE_S = 1e-3  # csgraph ignores zero weights
DIST_SIMPLIFY_M = 100.0  # zone simplification for node-to-zone distances
LIMIT_MARGIN_S = 15 * 60  # default per-origin Dijkstra limit = its time to the zone + this


def _first(v):
    return v[0] if isinstance(v, list) and v else v


def _base_hwy(h) -> str:
    h = str(_first(h) or "unclassified")
    return h.removesuffix("_link")


def _name(d: dict) -> str | None:
    n = d.get("name")
    if isinstance(n, list):
        n = " / ".join(dict.fromkeys(str(x) for x in n))
    ref = _first(d.get("ref"))
    if n and ref:
        return f"{ref} {n}"
    return n or (str(ref) if ref else None)


@dataclass
class EdgeInfo:
    hwy: str
    name: str | None
    length_m: float
    coords: list[tuple[float, float]] | None  # lon/lat incl. both ends; None = straight
    slip: bool = False  # *_link, or motorway with neither name nor ref (slip road)


class RoadGraph:
    """Node arrays, CSR travel-time matrices and edge attributes built from an osmnx graph."""

    def __init__(self, G: nx.MultiDiGraph, meta: dict | None = None):
        self.meta = meta or {}
        ids = np.fromiter(G.nodes, dtype=np.int64, count=len(G))
        self.n = ids.size
        self.idx = {int(n): i for i, n in enumerate(ids)}
        self.lon = np.array([G.nodes[n]["x"] for n in ids], float)
        self.lat = np.array([G.nodes[n]["y"] for n in ids], float)
        self.urban = np.array([bool(G.nodes[n].get("urban", False)) for n in ids])
        self.x, self.y = geo.xy(self.lon, self.lat)
        self.tree = cKDTree(np.column_stack([self.x, self.y]))

        best: dict[tuple[int, int], tuple[float, dict]] = {}
        for u, v, d in G.edges(data=True):
            key = (self.idx[u], self.idx[v])
            w = max(float(d.get("travel_time", 0.0)), MIN_EDGE_S)
            if key not in best or w < best[key][0]:
                best[key] = (w, d)
        self.edges: dict[tuple[int, int], EdgeInfo] = {}
        ui = np.empty(len(best), np.int32)
        vi = np.empty(len(best), np.int32)
        w = np.empty(len(best), float)
        rank = np.full(self.n, -1, np.int8)
        main_rank = np.full(self.n, -1, np.int8)  # best class over non-slip edges
        slip_e = np.zeros(len(best), bool)
        has_track = np.zeros(self.n, bool)
        has_road = np.zeros(self.n, bool)
        for k, ((a, b), (wt, d)) in enumerate(best.items()):
            ui[k], vi[k], w[k] = a, b, wt
            geom = d.get("geometry")
            raw = str(_first(d.get("highway")) or "")
            hwy = _base_hwy(raw)
            name = _name(d)
            slip = raw.endswith("_link") or (hwy == "motorway" and not name)
            slip_e[k] = slip
            self.edges[(a, b)] = EdgeInfo(
                hwy, name, float(d.get("length", 0.0)),
                list(geom.coords) if geom is not None else None, slip,
            )  # fmt: skip
            r = RANK.get(hwy, 0)
            rank[a] = max(rank[a], r)
            rank[b] = max(rank[b], r)
            if not slip:
                main_rank[a] = max(main_rank[a], r)
                main_rank[b] = max(main_rank[b], r)
            is_track = hwy == "track"
            has_track[[a, b]] |= is_track
            has_road[[a, b]] |= not is_track
        self.u, self.v, self.w = ui, vi, w
        self.slip_e = slip_e
        self.on_main = main_rank >= 0  # touches at least one non-slip road (checkpoint-able)
        self.node_rank = rank  # best class of any incident edge
        # preferred checkpoint spots: tertiary or bigger, or the last road node before a track
        self.preferred = (rank >= RANK["tertiary"]) | (has_track & has_road)
        self.csr = csr_matrix((w, (ui, vi)), shape=(self.n, self.n))
        self.rcsr = self.csr.T.tocsr()  # reversed graph: many sources -> one target
        self._rev_cache: OrderedDict[int, tuple[np.ndarray, np.ndarray]] = OrderedDict()
        self._lock = threading.Lock()

    # --- lookups ------------------------------------------------------------------------

    def snap(self, lon: float, lat: float) -> tuple[int, float]:
        """Nearest node index and straight-line distance in metres."""
        x, y = geo.xy(lon, lat)
        d, i = self.tree.query([float(x), float(y)])
        return int(i), float(d)

    def neighbors(self, i: int) -> list[int]:
        out = self.csr.indices[self.csr.indptr[i] : self.csr.indptr[i + 1]]
        inn = self.rcsr.indices[self.rcsr.indptr[i] : self.rcsr.indptr[i + 1]]
        return list(dict.fromkeys([*out.tolist(), *inn.tolist()]))

    def best_edge_at(self, i: int) -> EdgeInfo | None:
        """Biggest road through node i, ignoring slip roads unless there is nothing else."""
        best = None
        for j in self.neighbors(i):
            e = self.edges.get((i, j)) or self.edges.get((j, i))
            if e is None:
                continue
            key = (not e.slip, RANK.get(e.hwy, 0))
            if best is None or key > (not best.slip, RANK.get(best.hwy, 0)):
                best = e
        return best

    def nearest_edge_hwy(self, lon: float, lat: float, k: int = 8) -> str | None:
        """Highway class of the closest edge among those touching the k nearest nodes."""
        x, y = geo.xy(lon, lat)
        _, cand = self.tree.query([float(x), float(y)], k=min(k, self.n))
        best, best_d = None, np.inf
        for i in np.atleast_1d(cand):
            for j in self.neighbors(int(i)):
                e = self.edges.get((int(i), j)) or self.edges.get((j, int(i)))
                d = float(geo.dist_point_segment(x, y, self.x[i], self.y[i], self.x[j], self.y[j]))
                if e and d < best_d:
                    best, best_d = e.hwy, d
        return best

    def edge_coords(self, a: int, b: int) -> list[tuple[float, float]]:
        e = self.edges.get((a, b))
        if e is None or e.coords is None:
            return [(self.lon[a], self.lat[a]), (self.lon[b], self.lat[b])]
        return e.coords

    def path_coords(self, path: list[int]) -> list[tuple[float, float]]:
        if len(path) == 1:
            return [(self.lon[path[0]], self.lat[path[0]])]
        out: list[tuple[float, float]] = []
        for a, b in pairwise(path):
            c = self.edge_coords(a, b)
            out.extend(c if not out else c[1:])
        return out

    def path_length_m(self, path: list[int]) -> float:
        return float(sum(self.edges[(a, b)].length_m for a, b in pairwise(path)))

    # --- shortest paths -------------------------------------------------------------------

    def to_target(self, t: int, cutoff_s: float) -> tuple[np.ndarray, np.ndarray]:
        """ONE Dijkstra from t on the reversed graph: (seconds to t, next hop toward t)."""
        with self._lock:
            hit = self._rev_cache.get(t)
            if hit is not None:
                self._rev_cache.move_to_end(t)
                return hit
        d, p = dijkstra(self.rcsr, indices=t, return_predecessors=True, limit=cutoff_s)
        with self._lock:
            self._rev_cache[t] = (d, p)
            while len(self._rev_cache) > 16:
                self._rev_cache.popitem(last=False)
        return d, p

    @staticmethod
    def path_to_target(start: int, t: int, nxt: np.ndarray) -> list[int]:
        path = [start]
        while path[-1] != t:
            path.append(int(nxt[path[-1]]))
        return path

    @staticmethod
    def path_from_source(s: int, t: int, pred: np.ndarray) -> list[int]:
        path = [t]
        while path[-1] != s:
            path.append(int(pred[path[-1]]))
        return path[::-1]

    def without(self, removed: list[int]) -> csr_matrix:
        rm = np.zeros(self.n, bool)
        rm[removed] = True
        keep = ~(rm[self.u] | rm[self.v])
        return csr_matrix((self.w[keep], (self.u[keep], self.v[keep])), shape=(self.n, self.n))


def _weighted_median(values: list[float], weights: list[float]) -> float:
    order = np.argsort(values)
    v, w = np.asarray(values)[order], np.asarray(weights)[order]
    return float(v[np.searchsorted(np.cumsum(w), w.sum() / 2)])


def corine_urban_flags(lon: np.ndarray, lat: np.ndarray, buffer_m: float) -> np.ndarray:
    """True where a CORINE urban cell (class 4, core.landcover) is within buffer_m.

    Equivalent to is_urban() on every point within buffer_m, done once as a raster dilation.
    Points outside the raster are False.
    """
    from core.landcover import get_raster

    r = get_raster()
    px = buffer_m / r.resolution_m
    rad = int(np.ceil(px))
    yy, xx = np.ogrid[-rad : rad + 1, -rad : rad + 1]
    mask = binary_dilation(r.data == 4, structure=(xx * xx + yy * yy) <= px * px)
    x, y = r.to_grid.transform(np.asarray(lon, float), np.asarray(lat, float))
    col, row = ~r.transform * (np.asarray(x), np.asarray(y))
    ok = (row >= 0) & (col >= 0) & (row < mask.shape[0]) & (col < mask.shape[1])
    out = np.zeros(np.shape(lon), bool)
    out[ok] = mask[np.floor(row[ok]).astype(int), np.floor(col[ok]).astype(int)]
    return out


def corine_class_at(lon: float, lat: float) -> str | None:
    """CORINE class at a point, or None when the raster is unavailable."""
    try:
        from core.landcover import classes_at

        return classes_at([lon], [lat])[0]
    except Exception:
        log.warning("CORINE raster unavailable for access_type", exc_info=True)
        return None


def apply_urban_source(rg: RoadGraph) -> str:
    """Set rg.urban from routing.urban_source; returns the source actually used."""
    cfg = load_params()["routing"]
    if cfg.get("urban_source", "corine") == "corine":
        try:
            rg.urban = corine_urban_flags(rg.lon, rg.lat, cfg.get("urban_buffer_m", 200))
            return "corine"
        except Exception:
            log.warning("CORINE urban mask unavailable: using the OSM flags from the graph",
                        exc_info=True)  # fmt: skip
    return "osm"


def load_graph(path: Path) -> RoadGraph:
    with path.open("rb") as f:
        obj = pickle.load(f)  # our own file from scripts/build_road_graph.py
    if isinstance(obj, dict):
        return RoadGraph(obj["graph"], obj.get("meta"))
    return RoadGraph(obj)


@dataclass
class _Paths:
    """Route-hitting paths: weight per (origin, target) pair and node lists."""

    origins: list[int]
    targets: list[int]
    limits_s: list[float] = field(default_factory=list)  # per-origin Dijkstra limit (leak reuses)
    pairs: list[tuple[int, int]] = field(default_factory=list)  # (origin pos, target pos)
    weights: list[float] = field(default_factory=list)
    nodes: list[list[int]] = field(default_factory=list)
    seconds: list[float] = field(default_factory=list)  # travel time of each path

    @property
    def total(self) -> float:
        return float(sum(self.weights))


class OsmRoutingService:
    def __init__(self, path: str | Path | None = None, graph: RoadGraph | None = None):
        cfg = load_params()["routing"]
        self.path = Path(path) if path else ROOT / cfg["graph_path"]
        self._rg = graph
        self._tried = graph is not None
        self.urban_source = apply_urban_source(graph) if graph is not None else None
        self._lock = threading.Lock()
        self._mock = MockRoutingService()
        self._cp_cache: OrderedDict[str, CheckpointPlan] = OrderedDict()
        self._coll_cache: OrderedDict[tuple, np.ndarray] = OrderedDict()  # collector minutes

    # --- loading --------------------------------------------------------------------------

    def ensure_loaded(self) -> RoadGraph | None:
        if self._tried:
            return self._rg
        with self._lock:
            if not self._tried:
                try:
                    if not self.path.exists():
                        log.warning("road graph %s missing: ROUTING_BACKEND=osm falls back to "
                                    "the mock (run scripts/build_road_graph.py)", self.path)  # fmt: skip
                    else:
                        self._rg = load_graph(self.path)
                        self.urban_source = apply_urban_source(self._rg)
                        log.info("road graph loaded: %d nodes, %.0f %% urban (%s)", self._rg.n,
                                 100 * self._rg.urban.mean(), self.urban_source)  # fmt: skip
                except Exception:
                    log.exception("loading road graph %s failed: falling back to mock", self.path)
                    self._rg = None
                self._tried = True
        return self._rg

    @property
    def name(self) -> Literal["osm", "mock"]:
        return "osm" if self.ensure_loaded() is not None else "mock"

    # --- routes ---------------------------------------------------------------------------

    def route(self, start: Place, target: RouteTarget, *, dispatch: bool = True) -> Route:
        rg = self.ensure_loaded()
        if rg is None:
            return self._mock.route(start, target, dispatch=dispatch)
        try:
            r = self._route(rg, start, target, dispatch)
        except Exception:
            log.exception("osm route failed: mock fallback")
            r = None
        return r or self._mock.route(start, target, dispatch=dispatch)

    def _route(self, rg: RoadGraph, start: Place, target: RouteTarget, dispatch: bool):
        cfg = load_params()["routing"]
        ic = load_params()["interception"]
        t_idx, t_dist = rg.snap(target.lon, target.lat)
        s_idx, s_dist = rg.snap(start.lon, start.lat)
        secs, nxt = rg.to_target(t_idx, cfg["dijkstra_cutoff_min"] * 60)
        if not np.isfinite(secs[s_idx]):
            log.warning("no road path within cutoff from %s: mock fallback", start)
            return None
        path = rg.path_to_target(s_idx, t_idx, nxt)
        coords = rg.path_coords(path)
        approach_km = s_dist / 1000 if s_dist > 20 else 0.0  # start off the graph
        if approach_km:
            coords = [(start.lon, start.lat), *coords]
        drive_min = float(secs[s_idx]) / 60 + approach_km / cfg["approach_kmh"] * 60
        walk_km = t_dist / 1000 if t_dist > 20 else 0.0
        walk_from = None
        if walk_km:
            walk_from = len(coords) - 1
            coords = [*coords, (target.lon, target.lat)]
        access = self._access(rg, target, walk_km)
        coords = [tuple(geo.point_coords(a, b)) for a, b in coords]
        return Route(
            coords=coords,
            dispatch_min=float(ic["dispatch_delay_min"]) if dispatch else 0.0,
            drive_min=round(drive_min, 1),
            walk_min=round(walk_km / cfg["walk_kmh"] * 60, 1),
            drive_km=round(rg.path_length_m(path) / 1000 + approach_km, 2),
            walk_km=round(walk_km, 2),
            walk_from=walk_from,
            access_type=access,
        )

    @staticmethod
    def _access(rg: RoadGraph, target: RouteTarget, walk_km: float) -> str:
        cfg = load_params()["routing"]
        if walk_km > cfg["offroad_walk_km"] or walk_km > cfg["walk_max_km"]:
            return "offroad"
        if walk_km > cfg.get("offroad_landcover_walk_km", 0.3) and corine_class_at(
            target.lon, target.lat
        ) in ("forest", "wetland"):
            return "offroad"
        hwy = rg.nearest_edge_hwy(target.lon, target.lat)
        if hwy in ("track", "service", "unclassified"):
            return "track"
        return "road"  # tertiary or higher, residential, living_street

    # --- checkpoints ----------------------------------------------------------------------

    def checkpoints(
        self, zone_polygon: BaseGeometry, origins: list[Place], k: int, density=None
    ) -> CheckpointPlan:
        rg = self.ensure_loaded()
        if rg is None:
            return self._mock.checkpoints(zone_polygon, origins, k)
        key = hashlib.sha256(
            zone_polygon.wkb
            + repr([(o.name, round(o.lon, 5), round(o.lat, 5)) for o in origins]).encode()
            + repr(k).encode()
            + (b"" if density is None else np.asarray(density[2]).tobytes())
        ).hexdigest()
        with self._lock:
            if key in self._cp_cache:
                self._cp_cache.move_to_end(key)
                return self._cp_cache[key]
        try:
            plan = self._checkpoints(rg, zone_polygon, origins, k, density)
        except Exception:
            log.exception("osm checkpoints failed: mock fallback")
            return self._mock.checkpoints(zone_polygon, origins, k)
        with self._lock:
            self._cp_cache[key] = plan
            while len(self._cp_cache) > 32:
                self._cp_cache.popitem(last=False)
        return plan

    def _checkpoints(self, rg, zone_ll, origins, k, density) -> CheckpointPlan:
        cfg = load_params()["routing"]
        cc = cfg["checkpoints"]
        cutoff = cfg["dijkstra_cutoff_min"] * 60
        zone = geo.geom_to_metric(zone_ll)
        zone_buf = zone.buffer(cc["zone_buffer_m"])
        near_d = self._dist_to_zone(rg, zone_buf, cc["ring_km"][1] * 1000 + 2000)

        paths = self._route_hitting_paths(rg, zone_buf, near_d, origins, density, cutoff, cc)
        if not paths.weights:
            log.warning("route-hitting found no origin->zone paths: mock fallback")
            return self._mock.checkpoints(zone_ll, origins, k)

        ctx = {"rg": rg, "paths": paths, "near_d": near_d, "cutoff": cutoff, "rings": []}
        if zone.area / 1e6 <= cc["min_cut_max_area_km2"]:
            ctx["rings"] = self._ring_cuts(rg, near_d, cc["ring_radii_km"])
            sized = [(len(cut), r, cut) for r, cut in ctx["rings"] if cut is not None]
            if sized:
                size, r, cut = min(sized, key=lambda s: (s[0], s[1]))  # tie: smaller ring
                if 0 < size <= k:
                    plan = self._plan_from_cut(rg, cut, paths, cutoff, ring_km=r)
                    plan.context = ctx
                    return plan
        plan = self._greedy(rg, near_d, paths, k, cutoff, cc)
        plan.context = ctx
        return plan

    @staticmethod
    def _dist_to_zone(rg: RoadGraph, zone_buf, max_m: float) -> np.ndarray:
        """Metres from each node to the buffered zone (exactly 0 inside); inf beyond max_m.

        Outside distances use the zone simplified to 100 m (KDE contours have thousands of
        vertices); the inside test uses the exact zone.
        """
        minx, miny, maxx, maxy = zone_buf.bounds
        sel = np.nonzero(
            (rg.x >= minx - max_m) & (rg.x <= maxx + max_m)
            & (rg.y >= miny - max_m) & (rg.y <= maxy + max_m)
        )[0]  # fmt: skip
        d = np.full(rg.n, np.inf)
        simple = zone_buf.simplify(DIST_SIMPLIFY_M)
        d[sel] = np.maximum(shapely.distance(simple, shapely.points(rg.x[sel], rg.y[sel])), 1.0)
        inside = shapely.contains_xy(zone_buf, rg.x[sel], rg.y[sel])
        d[sel[inside]] = 0.0
        d[d > max_m] = np.inf
        return d

    def _route_hitting_paths(self, rg, zone_buf, near_d, origins, density, cutoff, cc) -> _Paths:
        inside = np.nonzero(near_d == 0)[0]
        seed = int(hashlib.sha256(zone_buf.wkb).hexdigest()[:8], 16)
        r = np.random.default_rng(seed)
        if inside.size == 0:  # zone without roads: the nodes closest to its centre
            c = zone_buf.centroid
            _, inside = rg.tree.query([c.x, c.y], k=min(5, rg.n))
            inside = np.atleast_1d(inside)
        w = np.ones(inside.size)
        if density is not None and len(density[2]):
            dx, dy, dm = (np.asarray(a, float) for a in density)
            dist, j = cKDTree(np.column_stack([dx, dy])).query(
                np.column_stack([rg.x[inside], rg.y[inside]])
            )
            w = np.where(dist <= 1500, dm[j], 0.0)
            if w.sum() <= 0:
                w = np.ones(inside.size)
        n_t = min(cc["max_targets"], int((w > 0).sum()))
        pick = r.choice(inside.size, size=n_t, replace=False, p=w / w.sum())
        targets = inside[pick].tolist()
        p_t = w[pick] / w[pick].sum()

        towns = [self._town_node(rg, zone_buf, near_d, o, cc) for o in origins]
        towns = list(dict.fromkeys(t for t in towns if t is not None))
        ring = self._ring_nodes(rg, zone_buf, near_d, cc)
        o_nodes = towns + [i for i in ring if i not in towns]
        o_w = [cc["weight_town"]] * len(towns) + [cc["weight_ring"]] * (len(o_nodes) - len(towns))

        # bound the forward runs: one multi-source reverse run gives each origin's time to the zone
        # per origin: its own time to the zone + margin (ring origins explore a small ball)
        to_zone = dijkstra(rg.rcsr, indices=targets, min_only=True, limit=cutoff)
        margin = cc.get("path_margin_min", LIMIT_MARGIN_S / 60) * 60
        limits = [min(cutoff, float(to_zone[s]) + margin) for s in o_nodes]
        out = _Paths(origins=o_nodes, targets=targets, limits_s=limits)
        for oi, s in enumerate(o_nodes):
            if not np.isfinite(limits[oi]):
                continue
            D, P = dijkstra(rg.csr, indices=s, return_predecessors=True, limit=limits[oi])
            for ti, t in enumerate(targets):
                if s == t or not np.isfinite(D[t]):
                    continue
                out.pairs.append((oi, ti))
                out.weights.append(float(o_w[oi] * p_t[ti]))
                out.seconds.append(float(D[t]))
                out.nodes.append(rg.path_from_source(s, t, P))
        return out

    @staticmethod
    def _town_node(rg, zone_buf, near_d, o: Place, cc) -> int | None:
        """Snapped collector origin, moved out to >= origin_min_km from the zone if closer.

        A town next to the zone would make every path start inside the checkpoint band; we
        use the tertiary+ road node 10-13 km out in the town's direction instead.
        """
        i, _ = rg.snap(o.lon, o.lat)
        min_m = cc["origin_min_km"] * 1000
        if near_d[i] >= min_m:
            return i
        cand = np.nonzero(
            (near_d >= min_m) & (near_d <= min_m + 3000) & (rg.node_rank >= RANK["tertiary"])
        )[0]
        if cand.size == 0:
            return None
        c = zone_buf.centroid
        want = np.degrees(np.arctan2(rg.x[i] - c.x, rg.y[i] - c.y))
        got = np.degrees(np.arctan2(rg.x[cand] - c.x, rg.y[cand] - c.y))
        diff = np.abs((got - want + 180) % 360 - 180)
        return int(cand[np.argmin(diff)])

    @staticmethod
    def _ring_nodes(rg, zone_buf, near_d, cc) -> list[int]:
        lo, hi = (v * 1000 for v in cc["ring_km"])
        lo = max(lo, cc["origin_min_km"] * 1000)
        cand = np.nonzero((near_d >= lo) & (near_d <= hi) & (rg.node_rank >= RANK["tertiary"]))[0]
        if cand.size == 0:
            return []
        c = zone_buf.centroid
        bearing = np.degrees(np.arctan2(rg.x[cand] - c.x, rg.y[cand] - c.y)) % 360
        bins = (bearing // (360 / cc["ring_nodes"])).astype(int)
        mid = (lo + hi) / 2
        out = []
        for b in np.unique(bins):
            m = cand[bins == b]
            out.append(int(m[np.argmin(np.abs(near_d[m] - mid))]))
        return out

    def _greedy(self, rg, near_d, paths: _Paths, k, cutoff, cc) -> CheckpointPlan:
        cmax = cc["candidate_max_km"] * 1000
        hits: dict[int, set[int]] = {}
        skip_urban = cc.get("exclude_urban", True)
        for pi, nodes in enumerate(paths.nodes):
            for i in nodes:
                if 0 < near_d[i] <= cmax and rg.on_main[i] and not (skip_urban and rg.urban[i]):
                    hits.setdefault(i, set()).add(pi)
        if not hits:
            return CheckpointPlan(
                checkpoints=[], coverage=0.0, leak_share=1.0, leak_share_fast=1.0,
                median_detour_added_min=0.0,
            )  # fmt: skip
        wts = np.asarray(paths.weights)
        total = wts.sum()

        # merge candidates closer than merge_m (heaviest first)
        cand = sorted(hits, key=lambda i: -wts[list(hits[i])].sum())
        tree = cKDTree(np.column_stack([rg.x[cand], rg.y[cand]]))
        taken = np.zeros(len(cand), bool)
        clusters: list[tuple[int, set[int]]] = []
        for a in range(len(cand)):
            if taken[a]:
                continue
            members = [
                b
                for b in tree.query_ball_point([rg.x[cand[a]], rg.y[cand[a]]], cc["merge_m"])
                if not taken[b]
            ]
            taken[members] = True
            rep = next((cand[b] for b in sorted(members) if rg.preferred[cand[b]]), cand[a])
            clusters.append((rep, set().union(*(hits[cand[b]] for b in members))))

        covered: set[int] = set()
        chosen: list[tuple[int, float]] = []
        for _ in range(k):
            if not clusters:
                break
            gains = [wts[list(ps - covered)].sum() if ps - covered else 0.0 for _, ps in clusters]
            # score: gain, x non_preferred_factor off tertiary+ roads / road->track junctions
            factor = cc.get("non_preferred_factor", 1.0)
            score = [g * (1.0 if rg.preferred[n] else factor) for g, (n, _) in zip(gains, clusters)]
            # ties (within 0.1 %): bigger road first, then closer to the zone
            top = max(score)
            best = min(
                (i for i, s in enumerate(score) if s >= top - 1e-3 * total),
                key=lambda i: (-rg.node_rank[clusters[i][0]], near_d[clusters[i][0]]),
            )
            if gains[best] <= 0:
                break
            node, ps = clusters.pop(best)
            chosen.append((node, float(gains[best] / total)))
            covered |= ps
        cps = [
            self._checkpoint(rg, node, rank, share, "route_hitting")
            for rank, (node, share) in enumerate(chosen, start=1)
        ]
        coverage = round(float(wts[list(covered)].sum() / total), 4)
        return CheckpointPlan(
            cps, coverage, **self._leak(rg, [n for n, _ in chosen], paths, cutoff)
        )

    @staticmethod
    def _ring_cut(rg: RoadGraph, near_d: np.ndarray, r_m: float) -> list[int] | None:
        """Minimum node cut between the zone and a ring r_m around it (undirected, no slips).

        Max flow (scipy, C) on a split-node graph: each node v -> v_in -> v_out with capacity 1.
        Source -> nodes inside the zone; nodes on the ring (an edge leaves the disc) -> sink.
        """
        inside = near_d == 0
        sub_mask = near_d <= r_m
        u, v = rg.u[~rg.slip_e], rg.v[~rg.slip_e]
        iu, iv = sub_mask[u], sub_mask[v]
        ring = np.zeros(rg.n, bool)
        cross = iu ^ iv
        ring[u[cross & iu]] = True
        ring[v[cross & iv]] = True  # inside nodes count too: a road may leave the zone past r
        if not inside.any() or not ring.any():
            return None
        sub = np.nonzero(sub_mask)[0]
        m = sub.size
        loc = np.full(rg.n, -1)
        loc[sub] = np.arange(m)
        both = iu & iv
        a, b = loc[u[both]], loc[v[both]]
        pairs = np.unique(np.column_stack([np.r_[a, b], np.r_[b, a]]), axis=0)
        inf = m + 10
        S, T = 2 * m, 2 * m + 1
        k = np.arange(m)
        ins, rng_ = loc[np.nonzero(inside & sub_mask)[0]], loc[np.nonzero(ring)[0]]
        rows = np.r_[2 * k, 2 * pairs[:, 0] + 1, np.full(ins.size, S), 2 * rng_ + 1]
        cols = np.r_[2 * k + 1, 2 * pairs[:, 1], 2 * ins, np.full(rng_.size, T)]
        caps = np.r_[np.ones(m), np.full(len(pairs) + ins.size + rng_.size, inf)].astype(np.int32)
        C = csr_matrix((caps, (rows, cols)), shape=(2 * m + 2, 2 * m + 2))
        res = maximum_flow(C, S, T)
        if res.flow_value >= inf:
            return None
        R = (C - res.flow).tocsr()
        R.data[R.data < 0] = 0
        R.eliminate_zeros()
        reached = np.zeros(2 * m + 2, bool)
        reached[breadth_first_order(R, S, directed=True, return_predecessors=False)] = True
        cut = sub[np.nonzero(reached[2 * k] & ~reached[2 * k + 1])[0]]
        return sorted(int(i) for i in cut)

    def _ring_cuts(self, rg, near_d, radii_km) -> list[tuple[float, list[int] | None]]:
        return [(float(r), self._ring_cut(rg, near_d, r * 1000)) for r in radii_km]

    def _plan_from_cut(
        self, rg, cut: list[int], paths: _Paths, cutoff, ring_km=None
    ) -> CheckpointPlan:
        wts = np.asarray(paths.weights)
        through = {i: [pi for pi, nodes in enumerate(paths.nodes) if i in set(nodes)] for i in cut}
        own = np.array([wts[through[i]].sum() for i in cut])
        share = own / own.sum() if own.sum() > 0 else np.full(len(cut), 1 / len(cut))
        order = np.argsort(-share, kind="stable")
        cps = [
            self._checkpoint(rg, cut[j], rank, float(share[j]), "min_cut", ring_km)
            for rank, j in enumerate(order, start=1)
        ]
        covered = set().union(*(through[i] for i in cut))
        coverage = float(wts[list(covered)].sum() / wts.sum()) if covered else 0.0
        return CheckpointPlan(cps, round(coverage, 4), **self._leak(rg, cut, paths, cutoff))

    @staticmethod
    def _leak(rg, removed: list[int], paths: _Paths, cutoff) -> dict:
        """Leak test: remove the checkpoint nodes, let collectors re-route.

        leak_share: share of path weight that still reaches its target (strict);
        leak_share_fast: only re-routes adding < routing.leak_detour_min minutes;
        median_detour_added_min: weighted median of the added minutes over leaking paths.
        """
        if not removed:
            return {"leak_share": 1.0, "leak_share_fast": 1.0, "median_detour_added_min": 0.0}
        rm = set(removed)
        # same limit as the path search, so "leak" means a detour of comparable length
        G2 = rg.without(removed)
        used = sorted({oi for oi, _ in paths.pairs})
        D = {
            oi: dijkstra(G2, indices=paths.origins[oi], limit=min(cutoff, paths.limits_s[oi]))
            for oi in used
        }
        fast_s = load_params()["routing"]["leak_detour_min"] * 60
        leaked = fast = 0.0
        detours, dw = [], []
        for (oi, ti), w, t0 in zip(paths.pairs, paths.weights, paths.seconds):
            s, t = paths.origins[oi], paths.targets[ti]
            if s in rm or t in rm or not np.isfinite(D[oi][t]):
                continue
            added = max(float(D[oi][t]) - t0, 0.0)
            leaked += w
            fast += w if added < fast_s else 0.0
            detours.append(added / 60)
            dw.append(w)
        total = paths.total
        return {
            "leak_share": round(leaked / total, 4),
            "leak_share_fast": round(fast / total, 4),
            "median_detour_added_min": round(_weighted_median(detours, dw), 1) if detours else None,
        }

    @staticmethod
    def _checkpoint(
        rg, node: int, rank: int, share: float, method: str, ring_km=None
    ) -> Checkpoint:
        e = rg.best_edge_at(node)
        hwy = e.hwy if e else "unclassified"
        name = (e.name if e else None) or f"unnamed {hwy} road"
        return Checkpoint(
            lon=float(rg.lon[node]), lat=float(rg.lat[node]), rank=rank,
            covers_share=round(share, 4), road_name=name,
            road_class=SCHEMA_CLASS.get(hwy, "unclassified"), method=method, ring_km=ring_km,
        )  # fmt: skip

    # --- crew feasibility support -----------------------------------------------------------

    def alternatives(self, plan: CheckpointPlan, checkpoint: Checkpoint, n: int = 8) -> list:
        """Replacement points for a checkpoint a crew cannot reach in time.

        Nodes further along the collector paths through it, toward the zone (collectors pass
        them later): outside the zone, on a main road, not urban. Heaviest paths first.
        """
        ctx = plan.context
        if not ctx:
            return []
        rg, paths, near_d = ctx["rg"], ctx["paths"], ctx["near_d"]
        node, _ = rg.snap(checkpoint.lon, checkpoint.lat)
        order = np.argsort(-np.asarray(paths.weights))
        seen: list[int] = []
        for pi in order:
            nodes = paths.nodes[pi]
            if node not in nodes:
                continue
            for j in nodes[nodes.index(node) + 1 :]:
                if near_d[j] == 0:
                    break
                if rg.on_main[j] and not rg.urban[j] and j not in seen:
                    seen.append(j)
            if len(seen) >= n:
                break
        return [
            self._checkpoint(
                rg,
                j,
                checkpoint.rank,
                checkpoint.covers_share,
                checkpoint.method,
                checkpoint.ring_km,
            )
            for j in seen[:n]
        ]

    def first_feasible(self, crew: Place, alts: list, origins: list[Place]):
        """First alternative the crew reaches before the fastest collector: (alt, Route) or None.

        One forward Dijkstra from the crew and one from the collector origins evaluate all
        alternatives at once (instead of a reverse Dijkstra per alternative).
        """
        rg = self.ensure_loaded()
        if rg is None or not alts:
            return None
        cfg = load_params()["routing"]
        cutoff = cfg["dijkstra_cutoff_min"] * 60
        approach = cfg["approach_kmh"]
        dispatch = float(load_params()["interception"]["dispatch_delay_min"])

        def minutes_from(place):
            i, d = rg.snap(place.lon, place.lat)
            off = (d / 1000) / approach * 60 if d > 20 else 0.0
            return dijkstra(rg.csr, indices=i, limit=cutoff) / 60 + off

        crew_min = minutes_from(crew) + dispatch
        key = tuple((round(o.lon, 6), round(o.lat, 6)) for o in origins)
        with self._lock:
            coll_min = self._coll_cache.get(key)
        if coll_min is None:
            coll_min = np.min([minutes_from(o) for o in origins], axis=0)
            with self._lock:
                self._coll_cache[key] = coll_min
                while len(self._coll_cache) > 4:
                    self._coll_cache.popitem(last=False)
        for alt in alts:
            j, _ = rg.snap(alt.lon, alt.lat)
            if np.isfinite(crew_min[j]) and crew_min[j] < coll_min[j]:
                dest = RouteTarget(lon=alt.lon, lat=alt.lat, access_type="road")
                return alt, self.route(crew, dest)
        return None

    def reevaluate(self, plan: CheckpointPlan, checkpoints: list) -> CheckpointPlan:
        """Coverage and leak for a modified checkpoint set (same paths as `plan`)."""
        ctx = plan.context
        if not ctx:
            return self._mock.reevaluate(plan, checkpoints)
        rg, paths = ctx["rg"], ctx["paths"]
        nodes = [rg.snap(c.lon, c.lat)[0] for c in checkpoints]
        wts = np.asarray(paths.weights)
        hit = [pi for pi, ns in enumerate(paths.nodes) if set(ns) & set(nodes)]
        coverage = round(float(wts[hit].sum() / wts.sum()), 4) if hit else 0.0
        return CheckpointPlan(
            checkpoints, coverage, **self._leak(rg, nodes, paths, ctx["cutoff"]), context=ctx
        )
