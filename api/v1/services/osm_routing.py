"""OsmRoutingService: real road routing, ETAs and checkpoints on the OSM graph.

Selected with ROUTING_BACKEND=osm. Background loading and demo warm-up publish a
ready graph atomically; requests use a fixed mock service while loading. Each
route/checkpoint plan carries its own provenance. Invalid border inputs or unsafe
geometry produce shared 422 errors rather than unsafe mock substitution.

Shortest paths use scipy.sparse.csgraph.dijkstra on CSR travel-time matrices.
Reverse target searches are cached for crew and collector ETAs. Forecast staging
uses original pre-assimilation particles and a greedy discrete road p-median.

Checkpoint candidates share exact original-contour distance, LT, urban-buffer and
link-road filters. Route hitting credits only paths through the selected node.
Zones up to 40 km² search protected-node cuts at seven radii with sparse max-flow,
selecting the smallest cut and then the narrower radius. A limited staff budget
returns the most-used subset; strict/fast leak tests remove only staffed nodes.

"""

from __future__ import annotations

import hashlib
import logging
import pickle
import threading
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from itertools import pairwise
from pathlib import Path
from typing import Literal

import networkx as nx
import numpy as np
import shapely
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import breadth_first_order, dijkstra, maximum_flow
from scipy.spatial import cKDTree
from shapely.geometry import LineString, Point
from shapely.geometry.base import BaseGeometry

from api.v1.errors import ApiError
from api.v1.services import geo
from api.v1.services.routing import (
    Checkpoint,
    CheckpointPlan,
    MockRoutingService,
    Place,
    Route,
    RouteTarget,
)
from core.borders import covers_geometry, inside_lithuania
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


def _is_link(highway):
    values = highway if isinstance(highway, (list, tuple)) else [highway]
    return any(str(value).endswith("_link") for value in values)


def _is_slip(d: dict) -> bool:
    """Slip road: any *_link highway value, or a motorway with neither name nor ref."""
    return _is_link(d.get("highway")) or (
        _base_hwy(d.get("highway")) == "motorway" and not _name(d)
    )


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
    is_link: bool = False  # slip road: *_link, or motorway with neither name nor ref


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
        self.in_lithuania = inside_lithuania(self.lon, self.lat)
        self.has_link = np.zeros(self.n, bool)
        self.x, self.y = geo.xy(self.lon, self.lat)
        self.tree = cKDTree(np.column_stack([self.x, self.y]))

        best: dict[tuple[int, int], tuple[float, dict]] = {}
        for u, v, d in G.edges(data=True):
            key = (self.idx[u], self.idx[v])
            if _is_slip(d):  # every parallel edge counts, also slower ones
                self.has_link[[self.idx[u], self.idx[v]]] = True
            w = max(float(d.get("travel_time", 0.0)), MIN_EDGE_S)
            if key not in best or w < best[key][0]:
                best[key] = (w, d)
        self.edges: dict[tuple[int, int], EdgeInfo] = {}
        ui = np.empty(len(best), np.int32)
        vi = np.empty(len(best), np.int32)
        w = np.empty(len(best), float)
        rank = np.full(self.n, -1, np.int8)
        has_track = np.zeros(self.n, bool)
        has_road = np.zeros(self.n, bool)
        for k, ((a, b), (wt, d)) in enumerate(best.items()):
            ui[k], vi[k], w[k] = a, b, wt
            geom = d.get("geometry")
            hwy = _base_hwy(d.get("highway"))
            self.edges[(a, b)] = EdgeInfo(
                hwy, _name(d), float(d.get("length", 0.0)),
                list(geom.coords) if geom is not None else None,
                _is_slip(d),
            )  # fmt: skip
            r = RANK.get(hwy, 0)
            rank[a] = max(rank[a], r)
            rank[b] = max(rank[b], r)
            is_track = hwy == "track"
            has_track[[a, b]] |= is_track
            has_road[[a, b]] |= not is_track
        self.u, self.v, self.w = ui, vi, w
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

    def snap_visible(self, lon, lat, reachable=None):
        """Nearest reachable node with a complete LT-contained connector."""
        if not bool(inside_lithuania(lon, lat)):
            raise ApiError(422, "outside_lithuania", "Route endpoint is outside Lithuania (+100 m)")
        x, y = geo.xy(lon, lat)
        checked = set()
        for count in dict.fromkeys(min(v, self.n) for v in (1, 8, 32, 128, 512, 2048, self.n)):
            distances, nodes = self.tree.query([x, y], k=count)
            for node, distance in zip(np.atleast_1d(nodes), np.atleast_1d(distances)):
                node = int(node)
                if node in checked:
                    continue
                checked.add(node)
                if not self.in_lithuania[node] or (reachable is not None and not reachable[node]):
                    continue
                connector = LineString([(lon, lat), (self.lon[node], self.lat[node])])
                if covers_geometry(connector):
                    return node, float(distance)
        raise ApiError(
            422, "route_unreachable", "No reachable road node has an LT-contained connector"
        )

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
            key = (not e.is_link, RANK.get(e.hwy, 0))
            if best is None or key > (not best.is_link, RANK.get(best.hwy, 0)):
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
    """Exact distance to nearby CORINE urban cell rectangles, not their centers."""
    from core.landcover import get_raster

    raster = get_raster()
    x, y = raster.to_grid.transform(np.asarray(lon, float), np.asarray(lat, float))
    col, row = ~raster.transform * (np.asarray(x), np.asarray(y))
    col, row = np.asarray(col), np.asarray(row)
    base_col, base_row = np.floor(col).astype(int), np.floor(row).astype(int)
    width, height = abs(raster.transform.a), abs(raster.transform.e)
    radius = int(np.ceil(buffer_m / min(width, height))) + 1
    result = np.zeros(np.shape(lon), bool)
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            rr, cc = base_row + dy, base_col + dx
            valid = (
                (rr >= 0)
                & (cc >= 0)
                & (rr < raster.data.shape[0])
                & (cc < raster.data.shape[1])
                & ~result
            )
            positions = np.flatnonzero(valid)
            if not positions.size:
                continue
            urban = raster.data[rr[valid], cc[valid]] == 4
            distance_x = np.maximum(np.abs(col[valid] - cc[valid] - 0.5) - 0.5, 0) * width
            distance_y = np.maximum(np.abs(row[valid] - rr[valid] - 0.5) - 0.5, 0) * height
            result.flat[positions] |= urban & (distance_x**2 + distance_y**2 <= buffer_m**2)
    return result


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
    limits_s: list[float] = field(default_factory=list)  # per-origin path-search limit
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
        self._load_lock = threading.Lock()
        self._start_lock = threading.Lock()
        self._loading_started = graph is not None
        self._mock = MockRoutingService()
        self._cp_cache: OrderedDict[str, CheckpointPlan] = OrderedDict()
        self._cut_cache: OrderedDict[tuple, tuple] = OrderedDict()
        self._coll_cache: OrderedDict[tuple, np.ndarray] = OrderedDict()  # collector minutes
        self._staging_cache: OrderedDict[str, tuple] = OrderedDict()

    # --- loading --------------------------------------------------------------------------

    def start_loading(self):
        with self._start_lock:
            if self._loading_started or self._tried:
                return
            self._loading_started = True
        threading.Thread(target=self.ensure_loaded, name="road-graph-load", daemon=True).start()

    def ensure_loaded(self) -> RoadGraph | None:
        """Blocking preload for the background loader and explicit offline callers only."""
        if self._tried:
            return self._rg
        with self._load_lock:
            if not self._tried:
                try:
                    if not self.path.exists():
                        log.warning("road graph %s missing: using mock", self.path)
                        graph = None
                    else:
                        graph = load_graph(self.path)
                        self.urban_source = apply_urban_source(graph)
                        try:
                            self._warm_up(graph)
                        except Exception:
                            log.exception("routing warm-up failed; graph remains available")
                    self._rg = graph
                except Exception:
                    log.exception("loading road graph %s failed: using mock", self.path)
                    self._rg = None
                self._tried = True
        return self._rg

    def _warm_up(self, graph):
        cfg = load_params()
        places = [
            *cfg["scenario"]["crews"],
            *cfg["scenario"]["collector_origins"],
            *cfg["scenario"].get("demo_observations", {}).values(),
        ]
        for place in places:
            target, _ = graph.snap(place["lon"], place["lat"])
            graph.to_target(target, cfg["routing"]["dijkstra_cutoff_min"] * 60)
        # Default demo requests should exercise warmed routing, including staging
        # and all cut radii, rather than putting preprocessing on the first user.
        from datetime import date

        from api.v1.mocks import trajectories
        from api.v1.schemas import Observation
        from api.v1.services.landcover import get_landcover_service
        from api.v1.services.planner import sectors, select_target
        from api.v1.services.products import build_products
        from api.v1.services.staging import choose_positions

        night = date.fromisoformat(cfg["demo_nights"][0]["night"])
        prior = trajectories.simulate(
            night, cfg["balloon"]["n_runs_ui"], trajectories.default_seed(str(night)), {}
        )
        forecast = build_products(prior)
        crews = [Place(c["lon"], c["lat"], id=c["id"]) for c in cfg["scenario"]["crews"]]
        staged, _ = choose_positions(self, graph, forecast.particles, crews)
        products = [forecast]
        observation = cfg["scenario"].get("demo_observations", {}).get(str(night))
        if observation:
            products.append(
                build_products(trajectories.assimilate(prior, Observation(**observation)))
            )
        origins = [Place(**o) for o in cfg["scenario"]["collector_origins"]]
        self._collector_minutes(graph, origins)  # crew feasibility reads it on every /plan
        cover = get_landcover_service()
        for product in products:
            density = sectors(product)
            count = min(3, max(0, len(crews) - 1))
            cp = self._checkpoints(graph, product.contours_ll[0.8], origins, count, density)
            with self._lock:
                self._cp_cache[
                    self._checkpoint_key(product.contours_ll[0.8], origins, count, density)
                ] = cp
            for positions in (crews, staged):
                target = select_target(product, 0.8, positions, cover)
                destination = RouteTarget(target["lon"], target["lat"], target["access_type"])
                for place in [*positions, *origins]:
                    self._route(graph, place, destination, dispatch=True)
                for checkpoint in cp.checkpoints:
                    for place in positions:
                        self._route(
                            graph, place, RouteTarget(checkpoint.lon, checkpoint.lat), dispatch=True
                        )

    def ready_graph(self):
        if not self._tried:
            self.start_loading()
        return self._rg if self._tried else None

    @property
    def status(self):
        if self._tried:
            return "ready" if self._rg is not None else "unavailable"
        return "loading" if self.path.exists() else "unavailable"

    @property
    def name(self) -> Literal["osm", "mock"]:
        return "osm" if self._tried and self._rg is not None else "mock"

    def for_request(self):
        if self.ready_graph() is not None:
            return self
        return MockRoutingService(warnings=(f"routing_{self.status}: /plan uses the mock",))

    def stage(self, particles, crews):
        from api.v1.services.staging import choose_positions

        graph = self.ready_graph()
        if graph is None:
            return crews, [
                "Forecast staging unavailable while routing is not ready; using stations"
            ]
        return choose_positions(self, graph, particles, crews)

    # --- routes ---------------------------------------------------------------------------

    def route(self, start: Place, target: RouteTarget, *, dispatch: bool = True) -> Route:
        rg = self.ready_graph()
        if rg is None:
            return self._mock.route(start, target, dispatch=dispatch)
        try:
            r = self._route(rg, start, target, dispatch)
        except ApiError:
            raise
        except Exception:
            log.exception("osm route failed: mock fallback")
            r = None
        return r or self._mock.route(start, target, dispatch=dispatch)

    def _route(self, rg: RoadGraph, start: Place, target: RouteTarget, dispatch: bool):
        cfg = load_params()["routing"]
        ic = load_params()["interception"]
        t_idx, t_dist = rg.snap_visible(target.lon, target.lat)
        secs, nxt = rg.to_target(t_idx, cfg["dijkstra_cutoff_min"] * 60)
        s_idx, s_dist = rg.snap_visible(start.lon, start.lat, reachable=np.isfinite(secs))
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
        if len(coords) == 1:
            coords = [coords[0], coords[0]]
        line = Point(coords[0]) if all(p == coords[0] for p in coords) else LineString(coords)
        if not covers_geometry(line):
            raise ApiError(
                422, "route_outside_lithuania", "Complete route leaves Lithuania (+100 m)"
            )
        return Route(
            coords=coords,
            dispatch_min=float(ic["dispatch_delay_min"]) if dispatch else 0.0,
            drive_min=round(drive_min, 1),
            walk_min=round(walk_km / cfg["walk_kmh"] * 60, 1),
            drive_km=round(rg.path_length_m(path) / 1000 + approach_km, 2),
            walk_km=round(walk_km, 2),
            walk_from=walk_from,
            access_type=access,
            source="osm",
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
        rg = self.ready_graph()
        if rg is None:
            return self._mock.checkpoints(zone_polygon, origins, k)
        key = self._checkpoint_key(zone_polygon, origins, k, density)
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

    @staticmethod
    def _checkpoint_key(zone_polygon, origins, k, density):
        return hashlib.sha256(
            zone_polygon.wkb
            + repr([(o.name, round(o.lon, 5), round(o.lat, 5)) for o in origins]).encode()
            + repr(k).encode()
            + (b"" if density is None else b"".join(np.asarray(a).tobytes() for a in density))
        ).hexdigest()

    def _checkpoints(self, rg, zone_ll, origins, k, density) -> CheckpointPlan:
        cfg = load_params()["routing"]
        cc = cfg["checkpoints"]
        cutoff = cfg["dijkstra_cutoff_min"] * 60
        zone = geo.geom_to_metric(zone_ll)
        zone_buf = zone.buffer(cc["zone_buffer_m"])
        near_d = self._dist_to_zone(rg, zone, cc["ring_km"][1] * 1000 + 2000)

        paths = self._route_hitting_paths(rg, zone_buf, near_d, origins, density, cutoff, cc)
        if not paths.weights:
            log.warning("route-hitting found no origin->zone paths: mock fallback")
            return self._mock.checkpoints(zone_ll, origins, k)

        ctx = {"rg": rg, "paths": paths, "near_d": near_d, "cutoff": cutoff, "needed": None}
        if zone.area / 1e6 <= cc["min_cut_max_area_km2"]:
            radii = cc.get("ring_radii_km", [2, 4, 6, 8, 10, 12, 15])
            cut, radius, sizes = self._narrowest_cut(rg, near_d, radii, origins=paths.origins)
            if cut:
                result = self._plan_from_cut(rg, cut, paths, cutoff, k=k)
                result.cut_sizes_by_ring = sizes
                for cp in result.checkpoints:
                    cp.ring_km = radius
                ctx.update(needed=len(cut), max_km=max(radius, self._max_dist_km()))
                result.context = ctx
                return result
        result = self._greedy(rg, near_d, paths, k, cutoff, cc)
        ctx["max_km"] = self._max_dist_km()
        result.context = ctx
        return result

    @staticmethod
    def _max_dist_km() -> float:
        return load_params()["routing"].get("checkpoint_max_dist_km", 3)

    def _narrowest_cut(self, rg, near_d, radii, origins=()):
        key = (
            hashlib.sha256(near_d.tobytes() + rg.urban.tobytes()).hexdigest(),
            tuple(radii),
            tuple(origins),
        )
        with self._lock:
            if key in self._cut_cache:
                return self._cut_cache[key]
        best, radius, sizes = None, None, {}
        for km in sorted(set(radii)):
            allowed = self._candidate_mask(rg, near_d, km)
            cut = self._min_cut(rg, near_d, km * 1000, allowed, origins=origins)
            sizes[km] = len(cut) if cut else None
            if cut and (best is None or (len(cut), km) < (len(best), radius)):
                best, radius = cut, km
        result = (best, radius, sizes)
        with self._lock:
            self._cut_cache[key] = result
            while len(self._cut_cache) > 16:
                self._cut_cache.popitem(last=False)
        return result

    @staticmethod
    def _dist_to_zone(rg: RoadGraph, zone_buf, max_m: float) -> np.ndarray:
        """Exact metres from each node to the supplied contour; infinity beyond max_m."""
        minx, miny, maxx, maxy = zone_buf.bounds
        sel = np.nonzero(
            (rg.x >= minx - max_m) & (rg.x <= maxx + max_m)
            & (rg.y >= miny - max_m) & (rg.y <= maxy + max_m)
        )[0]  # fmt: skip
        d = np.full(rg.n, np.inf)
        d[sel] = shapely.distance(zone_buf, shapely.points(rg.x[sel], rg.y[sel]))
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
        to_zone = dijkstra(rg.rcsr, indices=targets, min_only=True, limit=cutoff)
        # per origin: its own time to the zone + margin (ring origins explore a small ball)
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
        allowed = self._candidate_mask(rg, near_d, self._max_dist_km())
        hits: dict[int, set[int]] = {}
        for pi, nodes in enumerate(paths.nodes):
            for i in nodes:
                if allowed[i]:
                    hits.setdefault(i, set()).add(pi)
        if not hits:
            return CheckpointPlan(
                checkpoints=[], coverage=0.0, leak_share=1.0, leak_share_fast=1.0,
                median_detour_added_min=0.0, source="osm", sealed=False,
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
            clusters.append((rep, set(hits[rep])))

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
            cps,
            coverage,
            **self._leak(rg, [n for n, _ in chosen], paths, cutoff),
            source="osm",
            sealed=False,
        )

    @staticmethod
    def _candidate_mask(rg, near_d, max_km):
        """One eligibility rule for both selection methods, using the original contour."""
        return (near_d > 0) & (near_d <= max_km * 1000) & rg.in_lithuania & ~rg.urban & ~rg.has_link

    @staticmethod
    def _min_cut(rg, near_d, band_m, allowed=None, origins=()) -> list[int] | None:
        sub = np.flatnonzero(near_d <= band_m)
        if not sub.size or not np.any(near_d[sub] == 0):
            return None
        local = np.full(rg.n, -1, np.int32)
        local[sub] = np.arange(sub.size)
        u, v = local[rg.u], local[rg.v]
        keep = (u >= 0) & (v >= 0)
        boundary = np.unique(np.concatenate([u[(u >= 0) & (v < 0)], v[(v >= 0) & (u < 0)]]))
        # A long simplified edge may enter the zone straight from outside this
        # band. Keep that terminal, or an unblocked approach disappears.
        local_origins = local[np.asarray(origins, dtype=int)]
        boundary = np.unique(np.concatenate([boundary, local_origins[local_origins >= 0]]))
        if not boundary.size:
            return None
        inside = np.flatnonzero(near_d[sub] == 0)
        if allowed is None:
            allowed = OsmRoutingService._candidate_mask(rg, near_d, band_m / 1000)
        inf = int(np.count_nonzero(allowed[sub])) + 1
        n = sub.size
        source, sink = 2 * n, 2 * n + 1
        # Split nodes; roads are undirected for a conservative roadblock cut.
        # Ineligible nodes have effectively infinite capacity, so they remain
        # traversable and cannot disappear from the topology.
        rows = np.concatenate(
            [
                2 * np.arange(n),
                2 * u[keep] + 1,
                2 * v[keep] + 1,
                np.full(boundary.size, source),
                2 * inside + 1,
            ]
        )
        cols = np.concatenate(
            [
                2 * np.arange(n) + 1,
                2 * v[keep],
                2 * u[keep],
                2 * boundary,
                np.full(inside.size, sink),
            ]
        )
        capacity = np.concatenate(
            [
                np.where(allowed[sub], 1, inf),
                np.full(2 * keep.sum() + boundary.size + inside.size, inf),
            ]
        )
        matrix = csr_matrix((capacity.astype(np.int64), (rows, cols)), shape=(sink + 1, sink + 1))
        result = maximum_flow(matrix, source, sink)
        if result.flow_value >= inf:
            return None
        residual = matrix - result.flow
        residual.data = (residual.data > 0).astype(np.int64)
        residual.eliminate_zeros()
        reachable = np.zeros(sink + 1, bool)
        reachable[
            breadth_first_order(residual, source, directed=True, return_predecessors=False)
        ] = True
        cut = reachable[2 * np.arange(n)] & ~reachable[2 * np.arange(n) + 1] & allowed[sub]
        return sub[cut].tolist()

    def _plan_from_cut(self, rg, cut: list[int], paths: _Paths, cutoff, k=None) -> CheckpointPlan:
        wts = np.asarray(paths.weights)
        through = {i: [pi for pi, nodes in enumerate(paths.nodes) if i in set(nodes)] for i in cut}
        covered: set[int] = set()
        remaining = set(cut)
        chosen, cps = [], []
        for rank in range(1, min(len(cut), len(cut) if k is None else k) + 1):
            node = min(remaining, key=lambda i: (-wts[list(set(through[i]) - covered)].sum(), i))
            gain = float(wts[list(set(through[node]) - covered)].sum() / paths.total)
            cps.append(self._checkpoint(rg, node, rank, gain, "min_cut"))
            chosen.append(node)
            covered.update(through[node])
            remaining.remove(node)
        coverage = float(wts[list(covered)].sum() / wts.sum()) if covered else 0.0
        leak = self._leak(rg, chosen, paths, cutoff)
        return CheckpointPlan(
            cps,
            round(coverage, 4),
            **leak,
            sealed=len(chosen) == len(cut) and leak["leak_share"] == 0,
            checkpoints_needed_to_seal=len(cut),
            source="osm",
        )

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
        # Strict leakage includes arbitrarily long reachable detours. The fast metric
        # separately checks the configured added-time threshold.
        D = dijkstra(rg.without(removed), indices=paths.origins)
        fast_s = load_params()["routing"]["leak_detour_min"] * 60
        leaked = fast = 0.0
        detours, dw = [], []
        for (oi, ti), w, t0 in zip(paths.pairs, paths.weights, paths.seconds):
            s, t = paths.origins[oi], paths.targets[ti]
            if s in rm or t in rm or not np.isfinite(D[oi, t]):
                continue
            added = max(float(D[oi, t]) - t0, 0.0)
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
    def _checkpoint(rg, node: int, rank: int, share: float, method: str) -> Checkpoint:
        e = rg.best_edge_at(node)
        hwy = e.hwy if e else "unclassified"
        name = (e.name if e else None) or f"unnamed {hwy} road"
        return Checkpoint(
            lon=float(rg.lon[node]), lat=float(rg.lat[node]), rank=rank,
            covers_share=round(share, 4), road_name=name,
            road_class=SCHEMA_CLASS.get(hwy, "unclassified"), method=method,
        )  # fmt: skip

    # --- crew feasibility support -----------------------------------------------------------

    def alternatives(self, plan: CheckpointPlan, checkpoint: Checkpoint, n: int = 8) -> list:
        """Replacement points for a checkpoint a crew cannot reach in time.

        Nodes further along the collector paths through it, toward the zone (collectors pass
        them later), that pass the shared placement filter. Heaviest paths first.
        """
        ctx = plan.context
        if not ctx:
            return []
        rg, paths, near_d = ctx["rg"], ctx["paths"], ctx["near_d"]
        allowed = self._candidate_mask(rg, near_d, ctx.get("max_km", self._max_dist_km()))
        node, _ = rg.snap(checkpoint.lon, checkpoint.lat)
        seen: list[int] = []
        for pi in np.argsort(-np.asarray(paths.weights), kind="stable"):
            nodes = paths.nodes[pi]
            if node not in nodes:
                continue
            for j in nodes[nodes.index(node) + 1 :]:
                if near_d[j] == 0:
                    break
                if allowed[j] and j not in seen:
                    seen.append(j)
            if len(seen) >= n:
                break
        out = []
        for j in seen[:n]:
            alt = self._checkpoint(rg, j, checkpoint.rank, 0.0, checkpoint.method)
            alt.ring_km = checkpoint.ring_km
            out.append(alt)
        return out

    @staticmethod
    def _minutes_from(rg: RoadGraph, place) -> np.ndarray:
        """Drive minutes from a place to every node (off-graph gap at approach_kmh)."""
        cfg = load_params()["routing"]
        i, d = rg.snap(place.lon, place.lat)
        off = (d / 1000) / cfg["approach_kmh"] * 60 if d > 20 else 0.0
        return dijkstra(rg.csr, indices=i, limit=cfg["dijkstra_cutoff_min"] * 60) / 60 + off

    def _collector_minutes(self, rg: RoadGraph, origins: list[Place]) -> np.ndarray:
        key = tuple((round(o.lon, 6), round(o.lat, 6)) for o in origins)
        with self._lock:
            cached = self._coll_cache.get(key)
        if cached is not None:
            return cached
        minutes = np.min([self._minutes_from(rg, o) for o in origins], axis=0)
        with self._lock:
            self._coll_cache[key] = minutes
            while len(self._coll_cache) > 4:
                self._coll_cache.popitem(last=False)
        return minutes

    def first_feasible(self, crew: Place, alts: list, origins: list[Place]):
        """First alternative the crew reaches before the fastest collector: (alt, Route) or None.

        One forward Dijkstra from the crew and one per collector origin (cached) evaluate all
        alternatives at once.
        """
        rg = self.ready_graph()
        if rg is None or not alts:
            return None
        dispatch = float(load_params()["interception"]["dispatch_delay_min"])
        crew_min = self._minutes_from(rg, crew) + dispatch
        coll_min = self._collector_minutes(rg, origins)
        for alt in alts:
            j, _ = rg.snap(alt.lon, alt.lat)
            if np.isfinite(crew_min[j]) and crew_min[j] < coll_min[j]:
                return alt, self.route(crew, RouteTarget(lon=alt.lon, lat=alt.lat))
        return None

    def reevaluate(self, plan: CheckpointPlan, checkpoints: list) -> CheckpointPlan:
        """Coverage, marginal shares, leak and seal for a modified (final, staffed) set."""
        ctx = plan.context
        if not ctx:
            return self._mock.reevaluate(plan, checkpoints)
        rg, paths = ctx["rg"], ctx["paths"]
        nodes = [rg.snap(c.lon, c.lat)[0] for c in checkpoints]
        wts = np.asarray(paths.weights)
        through = {i: {pi for pi, ns in enumerate(paths.nodes) if i in ns} for i in set(nodes)}
        covered: set[int] = set()
        final = []
        for c, i in zip(checkpoints, nodes):
            gain = wts[list(through[i] - covered)].sum() / paths.total if through[i] else 0.0
            covered |= through[i]
            final.append(replace(c, covers_share=round(float(gain), 4)))
        coverage = round(float(wts[list(covered)].sum() / paths.total), 4) if covered else 0.0
        leak = self._leak(rg, sorted(set(nodes)), paths, ctx["cutoff"])
        needed = ctx.get("needed")
        sealed = needed is not None and len(set(nodes)) >= needed and leak["leak_share"] == 0
        return CheckpointPlan(
            final, coverage, **leak, sealed=sealed, checkpoints_needed_to_seal=needed,
            cut_sizes_by_ring=plan.cut_sizes_by_ring, source="osm", context=ctx,
        )  # fmt: skip
