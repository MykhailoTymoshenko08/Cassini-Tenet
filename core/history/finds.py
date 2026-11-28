"""Read the hand-built finds dataset (data/history/finds.csv)."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date

from core.config import data_path


@dataclass
class Find:
    date: date
    night: date | None
    kind: str
    district: str | None
    village: str | None
    lat: float | None
    lon: float | None
    count: int | None
    cargo: str | None
    source_url: str

    @property
    def precision(self) -> str:
        if self.lat is not None and self.lon is not None:
            return "village" if self.village else "point"
        return "district"


def _opt(v: str | None) -> str | None:
    v = (v or "").strip()
    return v or None


def load_finds() -> list[Find]:
    path = data_path("finds")
    if not path.exists():
        return []
    out = []
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            lat, lon, n, night = (_opt(row.get(k)) for k in ("lat", "lon", "count", "night"))
            out.append(
                Find(
                    date=date.fromisoformat(row["date"].strip()),
                    night=date.fromisoformat(night) if night else None,
                    kind=_opt(row.get("kind")) or "balloon",
                    district=_opt(row.get("district")),
                    village=_opt(row.get("village")),
                    lat=float(lat) if lat else None,
                    lon=float(lon) if lon else None,
                    count=int(n) if n else None,
                    cargo=_opt(row.get("cargo")),
                    source_url=row["source_url"].strip(),
                )
            )
    return out
