"""Field reports (POST /api/v1/finds): SQLite storage, record building, launch statistics.

A border guard reports a find from the phone (GNSS fix) or, in the laptop demo, from a map
click. The report is stored first, then backtracked through the ModelAdapter; a failed
backtrack never loses the report.

Storage: SQLite at `field_reports.db_path` (default data/reports/finds.db, git-ignored),
override with env FINDS_DB (":memory:" works for tests). WAL mode, one connection behind a
lock (FastAPI runs sync endpoints in a thread pool). Created on startup or first use.

Launch statistics: the stored backtrack launch-point samples of every field report, each
find weighted equally, combined with the existing KDE / HPD contour and hotspot code. This is
aggregated launch-area evidence, NOT model training: no model parameter changes.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

from api.v1 import PREFIX
from api.v1.schemas import FieldFindRequest
from api.v1.services import planner
from api.v1.services.finds import FieldFind
from api.v1.services.model_adapter import ParticleSet, SimulationResult
from api.v1.services.products import build_products, contours_fc
from core.config import ROOT, load_params

FOUND_BY = "field report"
# UI text after "Position: ". The browser does not say which constellation produced the fix,
# so never claim it was Galileo-verified.
POSITION_NOTES = {"gnss": "GNSS (Galileo-enabled)", "map_click": "Map click (demo)"}

DB_SCHEMA = """
CREATE TABLE IF NOT EXISTS field_finds (
    event_id TEXT PRIMARY KEY,
    client_request_id TEXT UNIQUE,
    lon REAL NOT NULL,
    lat REAL NOT NULL,
    time TEXT NOT NULL,             -- find time, ISO 8601 with offset as sent
    accuracy_m REAL NOT NULL,
    position_source TEXT NOT NULL,  -- gnss | map_click
    type TEXT NOT NULL,
    packs INTEGER,
    notes TEXT,
    night_of TEXT NOT NULL,         -- derived: evening date, Europe/Vilnius
    report_date TEXT NOT NULL,      -- derived: local date the report was received
    time_local TEXT NOT NULL,       -- derived: HH:MM, Europe/Vilnius
    synthetic INTEGER NOT NULL,     -- derived: 1 for map_click
    backtrack_id TEXT,              -- null until (or unless) the backtrack succeeds
    backtrack_error TEXT,           -- set when the backtrack failed
    created_at TEXT NOT NULL        -- UTC ISO 8601
);
CREATE TABLE IF NOT EXISTS backtracks (
    backtrack_id TEXT PRIMARY KEY,
    event_id TEXT NOT NULL,
    response_json TEXT NOT NULL,    -- the POST /backtrack response body
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS backtracks_event ON backtracks (event_id);
"""


def _system_clock() -> datetime:
    return datetime.now(UTC)


_clock = _system_clock


def set_clock(fn=None) -> None:
    """Freeze "now" (contract examples); None restores the system clock."""
    global _clock
    _clock = fn or _system_clock


def now() -> datetime:
    return _clock()


def cfg() -> dict:
    return load_params()["field_reports"]


def _tz() -> ZoneInfo:
    return ZoneInfo(load_params()["timezone"])


def _iso_utc(t: datetime) -> str:
    return t.astimezone(UTC).isoformat().replace("+00:00", "Z")


def night_of(t: datetime) -> date:
    """Evening date of the night (Europe/Vilnius): local time before 12:00 -> previous date."""
    return (t.astimezone(_tz()) - timedelta(hours=12)).date()


def new_event_id(client_request_id: str | None) -> str:
    """FR-<10 hex>: from the idempotency key when given (stable), else random."""
    if client_request_id:
        h = hashlib.sha256(f"field-report:{client_request_id}".encode()).hexdigest()
    else:
        h = uuid.uuid4().hex
    return "FR-" + h[:10].upper()


def seed_for(event_id: str) -> int:
    return int(hashlib.sha256(f"backtrack:{event_id}".encode()).hexdigest()[:8], 16)


def backtrack_id_for(event_id: str, seed: int) -> str:
    return "bt_" + hashlib.sha256(f"{event_id}:{seed}".encode()).hexdigest()[:16]


def new_row(req: FieldFindRequest) -> dict:
    t = req.time
    local = t.astimezone(_tz())
    created = now()
    return {
        "event_id": new_event_id(req.client_request_id),
        "client_request_id": req.client_request_id,
        "lon": float(req.lon),
        "lat": float(req.lat),
        "time": t.isoformat(),
        "accuracy_m": float(req.accuracy_m),
        "position_source": req.position_source,
        "type": req.type,
        "packs": req.packs,
        "notes": req.notes,
        "night_of": night_of(t).isoformat(),
        "report_date": created.astimezone(_tz()).date().isoformat(),
        "time_local": local.strftime("%H:%M"),
        "synthetic": int(req.position_source == "map_click"),
        "backtrack_id": None,
        "backtrack_error": None,
        "created_at": _iso_utc(created),
    }


def same_request(row: dict, req: FieldFindRequest) -> bool:
    """A repeat with the same client_request_id must carry the same report."""
    return (
        row["lon"] == float(req.lon)
        and row["lat"] == float(req.lat)
        and datetime.fromisoformat(row["time"]) == req.time
        and row["accuracy_m"] == float(req.accuracy_m)
        and row["position_source"] == req.position_source
        and row["type"] == req.type
        and row["packs"] == req.packs
        and row["notes"] == req.notes
    )


def to_find(row: dict) -> FieldFind:
    """Stored row -> FieldFind (the same Feature schema as the CSV finds)."""
    eid, ps = row["event_id"], row["position_source"]
    return FieldFind(
        event_id=eid,
        type=row["type"],
        country="LT",
        night_of=date.fromisoformat(row["night_of"]),
        report_date=date.fromisoformat(row["report_date"]),
        time_local=row["time_local"],
        municipality=None,  # no municipality polygon helper yet (mock centroids only)
        place=None,
        count=None,
        packs=row["packs"],
        found_by=FOUND_BY,
        precision="point",
        terrain=None,
        source_url=f"{PREFIX}/finds/{eid}",
        notes=row["notes"],
        municipalities=[],
        lon=row["lon"],
        lat=row["lat"],
        extra={
            "origin": "field_report",
            "position_source": ps,
            "accuracy_m": row["accuracy_m"],
            "backtrack_id": row["backtrack_id"],
            "position_note": POSITION_NOTES[ps],
            "synthetic": bool(row["synthetic"]),
        },
    )


def row_warnings(row: dict) -> list[str]:
    out = []
    warn_m = cfg()["accuracy_warn_m"]
    if row["accuracy_m"] > warn_m:
        out.append(
            f"accuracy_m {row['accuracy_m']:g} > {warn_m:g} m: position is approximate; "
            "the backtrack starts from the reported point"
        )
    if row["backtrack_error"]:
        out.append(
            f"backtrack failed ({row['backtrack_error']}); the find is stored, "
            "launch zone unavailable"
        )
    return out


# --- storage ---------------------------------------------------------------------------


class FieldFindStore:
    def __init__(self, path: str):
        self.path = path
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        # one POST /finds at a time: makes the idempotency check + insert + backtrack atomic
        self.report_lock = threading.Lock()
        self._stats: dict | None = None
        self._con = sqlite3.connect(path, check_same_thread=False)
        self._con.row_factory = sqlite3.Row
        with self._lock:
            self._con.execute("PRAGMA journal_mode=WAL")
            self._con.execute("PRAGMA busy_timeout=5000")
            self._con.executescript(DB_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._con.close()

    def _one(self, sql: str, args=()) -> dict | None:
        with self._lock:
            r = self._con.execute(sql, args).fetchone()
        return None if r is None else dict(r)

    def insert(self, row: dict) -> None:
        cols = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        with self._lock, self._con:
            self._con.execute(
                f"INSERT INTO field_finds ({cols}) VALUES ({marks})", list(row.values())
            )
            self._stats = None

    def set_backtrack(
        self, event_id: str, backtrack_id: str | None, body: dict | None, error: str | None
    ) -> None:
        with self._lock, self._con:
            if body is not None:
                self._con.execute(
                    "INSERT OR REPLACE INTO backtracks VALUES (?, ?, ?, ?)",
                    (backtrack_id, event_id, json.dumps(body), _iso_utc(now())),
                )
            self._con.execute(
                "UPDATE field_finds SET backtrack_id = ?, backtrack_error = ? WHERE event_id = ?",
                (backtrack_id, error, event_id),
            )
            self._stats = None

    def get(self, event_id: str) -> dict | None:
        return self._one("SELECT * FROM field_finds WHERE event_id = ?", (event_id,))

    def by_client_request_id(self, cid: str) -> dict | None:
        return self._one("SELECT * FROM field_finds WHERE client_request_id = ?", (cid,))

    def rows(self) -> list[dict]:
        """Newest report first."""
        with self._lock:
            rs = self._con.execute(
                "SELECT * FROM field_finds ORDER BY created_at DESC, rowid DESC"
            ).fetchall()
        return [dict(r) for r in rs]

    def backtrack(self, backtrack_id: str | None) -> dict | None:
        if backtrack_id is None:
            return None
        r = self._one(
            "SELECT response_json FROM backtracks WHERE backtrack_id = ?", (backtrack_id,)
        )
        return None if r is None else json.loads(r["response_json"])

    def backtrack_for_event(self, event_id: str) -> dict | None:
        r = self._one(
            "SELECT response_json FROM backtracks WHERE event_id = ? ORDER BY created_at DESC",
            (event_id,),
        )
        return None if r is None else json.loads(r["response_json"])

    def delete_field_reports(self) -> int:
        with self._lock, self._con:
            ids = [r[0] for r in self._con.execute("SELECT event_id FROM field_finds")]
            self._con.executemany("DELETE FROM backtracks WHERE event_id = ?", [(i,) for i in ids])
            self._con.execute("DELETE FROM field_finds")
            self._stats = None
        return len(ids)

    def launch_stats(self) -> dict:
        """Cached aggregate; recomputed after every write (see refresh_stats)."""
        with self._lock:
            if self._stats is None:
                with self._con:
                    rs = self._con.execute(
                        "SELECT f.event_id, f.synthetic, f.night_of, b.response_json, b.created_at "
                        "FROM field_finds f JOIN backtracks b ON b.backtrack_id = f.backtrack_id "
                        "ORDER BY f.created_at, f.event_id"
                    ).fetchall()
                self._stats = compute_launch_stats([dict(r) for r in rs])
            return self._stats

    def refresh_stats(self) -> dict:
        with self._lock:
            self._stats = None
            return self.launch_stats()


_store: FieldFindStore | None = None
_store_lock = threading.Lock()


def db_path() -> str:
    return os.environ.get("FINDS_DB") or str(ROOT / cfg()["db_path"])


def get_store() -> FieldFindStore:
    """The store for the current FINDS_DB (reopened when the env var changes, e.g. in tests)."""
    global _store
    path = db_path()
    with _store_lock:
        if _store is None or _store.path != path:
            if _store is not None:
                _store.close()
            _store = FieldFindStore(path)
        return _store


def reset_store() -> None:
    """Close the store; the next get_store() reopens it from disk (tests: server restart)."""
    global _store
    with _store_lock:
        if _store is not None:
            _store.close()
        _store = None


# --- launch statistics -----------------------------------------------------------------

EMPTY_STATS = {
    "n_finds_used": 0,
    "n_synthetic_finds": 0,
    "top_hotspots": [],
    "launch_density": {"type": "FeatureCollection", "features": []},
    "updated_at": None,
    "source": "mock",
}


def compute_launch_stats(rows: list[dict]) -> dict:
    """Combine stored launch-point samples, equal weight per find; reuse KDE/contours/hotspots."""
    lons, lats, ws, sources, nights = [], [], [], set(), []
    n_syn = 0
    updated = None
    for r in rows:
        body = json.loads(r["response_json"])
        feats = body["launch_points"]["features"]
        w = np.array([f["properties"]["weight"] for f in feats], float)
        if not feats or w.sum() <= 0:
            continue
        lons.append([f["geometry"]["coordinates"][0] for f in feats])
        lats.append([f["geometry"]["coordinates"][1] for f in feats])
        ws.append(w / w.sum())
        sources.add(body["meta"]["source"])
        nights.append(r["night_of"])
        n_syn += bool(r["synthetic"])
        updated = max(updated or r["created_at"], r["created_at"])
    n = len(ws)
    if n == 0:
        return dict(EMPTY_STATS)
    ps = ParticleSet(
        lon=np.concatenate(lons), lat=np.concatenate(lats), weight=np.concatenate(ws) / n
    )
    # one provenance for the aggregate: mock if any part is mock, demo_cached only if all are
    source = ("mock" if "mock" in sources or not sources
              else "demo_cached" if sources == {"demo_cached"} else "era5_backtest")  # fmt: skip
    res = SimulationResult.from_particles(
        ps, kind="backtrack", night=date.fromisoformat(max(nights)), seed=0,
        source=source, synthetic=n_syn > 0,
    )  # fmt: skip
    pr = build_products(res)
    return {
        "n_finds_used": n,
        "n_synthetic_finds": n_syn,
        "top_hotspots": planner.hotspots(pr),
        "launch_density": contours_fc(pr),
        "updated_at": updated,
        "source": source,
    }


def launch_prior() -> list[dict] | None:
    """Hotspots for ModelAdapter.simulate(params.launch_prior) when model.use_launch_prior."""
    if not load_params().get("model", {}).get("use_launch_prior", False):
        return None
    hs = get_store().launch_stats()["top_hotspots"]
    return hs or None
