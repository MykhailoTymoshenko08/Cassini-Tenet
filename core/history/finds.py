"""Read the hand-built finds dataset (data/history/finds.csv).

Columns: event_id, type, country, night_of, report_date, time_local, municipality, place,
count, packs, found_by, precision, terrain, source_url, notes.

- `night_of`: evening date of the night (Europe/Vilnius); may be empty.
- `municipality`: one name, or several separated by " / " (precision = district-set).
- No coordinates yet: geocoding happens downstream.

Override the file with the FINDS_CSV env var.
"""

from __future__ import annotations

import csv
import os
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from core.config import data_path

COLUMNS = (
    "event_id", "type", "country", "night_of", "report_date", "time_local", "municipality",
    "place", "count", "packs", "found_by", "precision", "terrain", "source_url", "notes",
)  # fmt: skip
TYPES = ("balloon", "drone", "cache", "pickup", "unknown")
PRECISIONS = ("point", "village", "district", "district-set", "none")
COUNTRIES = ("LT", "LV")
MUNICIPALITY_SEP = " / "


class FindsFormatError(ValueError):
    """The CSV has missing columns or invalid values."""


@dataclass
class Find:
    event_id: str
    type: str
    country: str
    night_of: date | None
    report_date: date | None
    time_local: str | None
    municipality: str | None
    place: str | None
    count: int | None
    packs: int | None
    found_by: str | None
    precision: str
    terrain: str | None
    source_url: str | None
    notes: str | None
    municipalities: list[str] = field(default_factory=list)


def _opt(v: str | None) -> str | None:
    v = (v or "").strip()
    return v or None


def _int(v: str | None) -> int | None:
    """'25' -> 25, '~60' -> 60, '' / 'unknown' -> None."""
    m = re.search(r"\d+", v or "")
    return int(m.group()) if m else None


def _enum(v: str | None, allowed: tuple[str, ...], col: str, where: str) -> str:
    v = (v or "").strip()
    if v not in allowed:
        raise FindsFormatError(f"{where}: {col}={v!r}, expected one of {list(allowed)}")
    return v


def _date(v: str | None, col: str, where: str) -> date | None:
    v = _opt(v)
    if v is None:
        return None
    try:
        return date.fromisoformat(v)
    except ValueError as e:
        raise FindsFormatError(f"{where}: {col}={v!r} is not YYYY-MM-DD") from e


def split_municipalities(v: str | None) -> list[str]:
    return [m.strip() for m in (v or "").split(MUNICIPALITY_SEP.strip()) if m.strip()]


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
            eid = _opt(row["event_id"]) or f"row-{i + 1}"
            where = f"{p.name} {eid}"
            muni = _opt(row["municipality"])
            out.append(
                Find(
                    event_id=eid,
                    type=_enum(row["type"], TYPES, "type", where),
                    country=_enum(row["country"], COUNTRIES, "country", where),
                    night_of=_date(row["night_of"], "night_of", where),
                    report_date=_date(row["report_date"], "report_date", where),
                    time_local=_opt(row["time_local"]),
                    municipality=muni,
                    place=_opt(row["place"]),
                    count=_int(row["count"]),
                    packs=_int(row["packs"]),
                    found_by=_opt(row["found_by"]),
                    precision=_enum(row["precision"], PRECISIONS, "precision", where),
                    terrain=_opt(row["terrain"]),
                    source_url=_opt(row["source_url"]),
                    notes=_opt(row["notes"]),
                    municipalities=split_municipalities(muni),
                )
            )
    return out
