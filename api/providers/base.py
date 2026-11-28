"""Provider interface: every model-backed endpoint goes through one of these methods.

Swap the mock for real models by implementing this class and selecting it in
api/providers/__init__.py (env CASINNI_PROVIDER).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date, datetime

from api import schemas as s


class NightNotAvailable(Exception):
    """No wind data / forecast for the requested night. Mapped to HTTP 404."""


class Provider(ABC):
    name: s.Source

    @abstractmethod
    def nights(self, start: date, end: date) -> s.NightList: ...

    @abstractmethod
    def forecast(self, night: date, n_runs: int, max_cells: int) -> s.Forecast: ...

    @abstractmethod
    def observe(self, obs: s.ObservationIn, n_runs: int, max_cells: int) -> s.Forecast: ...

    @abstractmethod
    def patrols(self, req: s.PatrolRequest) -> s.PatrolPlan: ...

    @abstractmethod
    def backtrack(self, lat: float, lon: float, time: datetime, max_cells: int) -> s.Backtrack: ...

    @abstractmethod
    def drones(self, night: date, max_cells: int) -> s.DroneHotspots: ...

    @abstractmethod
    def validate(self, start: date, end: date) -> s.Validation: ...
