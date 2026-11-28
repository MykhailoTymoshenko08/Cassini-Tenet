"""Read the hand-built finds dataset (data/history/finds.csv).

Columns: event_id, type, night_of, municipality, place, count, packs, precision, terrain,
source_url. `night_of` is the evening date of the night (Europe/Vilnius). No coordinates yet:
geocoding happens downstream. Override the file with the FINDS_CSV env var.
"""

from __future__ import annotations

import csv
import os
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from core.config import data_path

COLUMNS = (
    "event_id", "type", "night_of", "municipality", "place",
    "count", "packs", "precision", "terrain", "source_url",
)  # fmt: skip


class FindsFormatError(ValueError):
    """The CSV header does not have the expected columns."""


@dataclass
class Find:
    event_id: str
    type: str | None
    night_of: date | None
    municipality: str | None
    place: str | None
    count: int | None
    packs: int | None
    precision: str | None
    terrain: str | None
    source_url: str | None


def _opt(v: str | None) -> str | None:
    v = (v or "").strip()
    return v or None


def _int(v: str | None) -> int | None:
    """'25' -> 25, '~60' -> 60, '' / 'unknown' -> None."""
    m = re.search(r"\d+", v or "")
    return int(m.group()) if m else None


def finds_path() -> Path:
    return Path(os.environ.get("FINDS_CSV") or data_path("finds"))


def load_finds(path: str | os.PathLike[str] | None = None) -> list[Find]:
    p = Path(path) if path else finds_path()
    if not p.exists():
        return []
    with p.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise FindsFormatError(f"{p.name}: missing columns {missing}")
        out = []
        for i, row in enumerate(reader):
            night = _opt(row["night_of"])
            out.append(
                Find(
                    event_id=_opt(row["event_id"]) or f"row-{i + 1}",
                    type=_opt(row["type"]),
                    night_of=date.fromisoformat(night) if night else None,
                    municipality=_opt(row["municipality"]),
                    place=_opt(row["place"]),
                    count=_int(row["count"]),
                    packs=_int(row["packs"]),
                    precision=_opt(row["precision"]),
                    terrain=_opt(row["terrain"]),
                    source_url=_opt(row["source_url"]),
                )
            )
    return out
