"""In-memory simulation store keyed by simulation_id. Lost on restart; no database (out of scope)."""

from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict
from dataclasses import dataclass

from api.v1.errors import ApiError
from api.v1.services.model_adapter import SimulationResult
from api.v1.services.products import Products

MAX_ENTRIES = 256


@dataclass
class StoredSimulation:
    simulation_id: str
    result: SimulationResult
    products: Products
    forecast: StoredSimulation | None = None


class SimulationStore:
    def __init__(self, max_entries: int = MAX_ENTRIES):
        self._d: OrderedDict[str, StoredSimulation] = OrderedDict()
        self._lock = threading.Lock()
        self._max = max_entries

    def put(self, item: StoredSimulation) -> None:
        with self._lock:
            self._d[item.simulation_id] = item
            self._d.move_to_end(item.simulation_id)
            while len(self._d) > self._max:
                self._d.popitem(last=False)

    def get(self, simulation_id: str) -> StoredSimulation:
        with self._lock:
            item = self._d.get(simulation_id)
            if item is not None:
                self._d.move_to_end(simulation_id)
        if item is None:
            raise ApiError(
                404, "simulation_not_found",
                f"unknown simulation_id {simulation_id!r} (expired or server restarted: "
                "call /simulate again)",
                {"simulation_id": simulation_id},
            )  # fmt: skip
        return item

    def clear(self) -> None:
        with self._lock:
            self._d.clear()


def make_id(*parts) -> str:
    """Deterministic id: same inputs -> same id (results are deterministic too)."""
    raw = json.dumps(parts, sort_keys=True, default=str)
    return "sim_" + hashlib.sha256(raw.encode()).hexdigest()[:16]


store = SimulationStore()
