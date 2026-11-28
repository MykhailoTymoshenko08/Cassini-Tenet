import logging
import os
from datetime import date, timedelta
from typing import Literal

from fastapi import APIRouter, Query, Request, Response

from api.v1.errors import ApiError
from api.v1.meta import make_meta
from api.v1.routers._common import FINDS_INVALID, NOT_FOUND, check_in_aoi, check_in_lithuania
from api.v1.schemas import (
    DeleteFindsResponse,
    ErrorResponse,
    FieldFindRequest,
    FieldFindResponse,
    Find,
    FindDetailResponse,
    FindsResponse,
    LaunchStatsResponse,
    ValidateRequest,
    ValidationResponse,
)
from api.v1.services import BackendNotAvailable, backtracks
from api.v1.services import field_finds as ffs
from api.v1.services import finds as fsvc
from api.v1.services.model_adapter import NightNotAvailable, get_model_adapter
from api.v1.store import store
from core.history.finds import load_finds

log = logging.getLogger(__name__)
router = APIRouter(tags=["analytics"])

Origin = Literal["historical", "field_report", "all"]
REPORT_ERRORS = {
    409: {"model": ErrorResponse, "description": "client_request_id reused with another report"}
}
FIND_NOT_FOUND = {404: {"model": ErrorResponse, "description": "Unknown event_id"}}
DEMO_ONLY = {403: {"model": ErrorResponse, "description": "DEMO_MODE=1 is not set"}}


def _filter(rows, night: date | None, type: str | None):
    if night is not None:
        rows = [f for f in rows if f.night_of == night]
    if type is not None:
        rows = [f for f in rows if (f.type or "").lower() == type.lower()]
    return rows


def _field_finds(night: date | None = None, type: str | None = None):
    return _filter([ffs.to_find(r) for r in ffs.get_store().rows()], night, type)


@router.get(
    "/finds",
    response_model=FindsResponse,
    responses=FINDS_INVALID,
    summary="Historical finds (mock geocoding) and field reports as GeoJSON",
)
def finds(
    request: Request,
    night: date | None = Query(None, description="Only finds with this night_of"),
    type: str | None = Query(None, description="Only this type (case-insensitive)"),
    origin: Origin = Query("all", description="historical, field_report or all"),
) -> dict:
    feats = []
    if origin != "historical":  # field reports first, newest first
        feats += fsvc.finds_fc(_field_finds(night, type))
    if origin != "field_report":
        feats += fsvc.finds_fc(_filter(load_finds(), night, type))
    synthetic = any(f["properties"]["synthetic"] for f in feats)
    return {
        "type": "FeatureCollection",
        "features": feats,
        "meta": make_meta(request, source="mock", synthetic=synthetic),
    }


# --- field reports -------------------------------------------------------------------


def _check_time(req: FieldFindRequest) -> None:
    c = ffs.cfg()
    t, now = req.time, ffs.now()
    latest = now + timedelta(minutes=c["max_future_min"])
    if t > latest:
        raise ApiError(
            422, "find_time_in_future",
            f"find time is more than {c['max_future_min']} min in the future",
            {"time": t.isoformat(), "latest": latest.isoformat()},
        )  # fmt: skip
    earliest = now - timedelta(days=c["max_age_days"])
    if req.position_source == "gnss" and t < earliest:
        raise ApiError(
            422, "find_time_too_old",
            f"find time is more than {c['max_age_days']} days old",
            {"time": t.isoformat(), "earliest": earliest.isoformat()},
        )  # fmt: skip


def _error_text(e: Exception) -> str:
    if isinstance(e, ApiError):
        return f"{e.code}: {e.message}"
    if isinstance(e, BackendNotAvailable):
        return f"backend_not_available: {e}"
    if isinstance(e, NightNotAvailable):
        return f"night_not_available: {e}"
    return "internal_error"


def _meta_source(bt: dict | None) -> str:
    if bt is not None:
        return bt["meta"]["source"]
    return "mock" if get_model_adapter().name == "mock" else "model"


def _stats_summary(st: dict) -> dict:
    return {k: st[k] for k in ("n_finds_used", "top_hotspots", "updated_at")}


def _report_body(request: Request, db, row: dict, extra_warnings=()) -> dict:
    bt = db.backtrack(row["backtrack_id"])
    return {
        "find": fsvc.finds_fc([ffs.to_find(row)])[0],
        "backtrack": bt,
        "launch_stats": _stats_summary(db.launch_stats()),
        "meta": make_meta(
            request,
            source=_meta_source(bt),
            synthetic=bool(row["synthetic"]),
            warnings=[*ffs.row_warnings(row), *extra_warnings],
        ),
    }


@router.post(
    "/finds",
    status_code=201,
    response_model=FieldFindResponse,
    responses={
        200: {"model": FieldFindResponse, "description": "Idempotent repeat"},
        **REPORT_ERRORS,
    },
    summary="Report a find from the field: store it, backtrack it, return the launch zone",
)
def report_find(req: FieldFindRequest, request: Request, response: Response) -> dict:
    db = ffs.get_store()
    with db.report_lock:
        if req.client_request_id:
            old = db.by_client_request_id(req.client_request_id)
            if old is not None:
                if not ffs.same_request(old, req):
                    raise ApiError(
                        409, "client_request_id_conflict",
                        "client_request_id was already used for a different report",
                        {"client_request_id": req.client_request_id, "event_id": old["event_id"]},
                    )  # fmt: skip
                response.status_code = 200
                return _report_body(
                    request, db, old, ["repeat of client_request_id: stored report returned"]
                )
        check_in_lithuania(req.lat, req.lon, "find")
        check_in_aoi(req.lat, req.lon, "find")
        _check_time(req)

        row = ffs.new_row(req)
        db.insert(row)  # stored before the backtrack: a report is never lost
        eid = row["event_id"]
        seed = ffs.seed_for(eid)
        # find time = upper bound on the landing time
        f = Find(lat=req.lat, lon=req.lon, time=req.time)
        try:
            adapter = get_model_adapter()
            body, result = backtracks.run(adapter, f, ffs.cfg()["n_particles"], seed)
            body["meta"] = make_meta(
                request, source=result.source, synthetic=result.synthetic or bool(row["synthetic"])
            )
            bt_id = ffs.backtrack_id_for(eid, seed)
            db.set_backtrack(eid, bt_id, body, None)
        except Exception as e:  # never lose a report: store it without a backtrack
            log.warning("backtrack for field report %s failed", eid, exc_info=True)
            db.set_backtrack(eid, None, None, _error_text(e))
        db.refresh_stats()
        return _report_body(request, db, db.get(eid))


@router.get(
    "/finds/{event_id}",
    response_model=FindDetailResponse,
    responses={**FIND_NOT_FOUND, **FINDS_INVALID},
    summary="One find (field report or historical) with its stored backtrack",
)
def find_detail(event_id: str, request: Request) -> dict:
    db = ffs.get_store()
    row = db.get(event_id)
    if row is not None:
        body = _report_body(request, db, row)
        body.pop("launch_stats")
        return body
    feat = next((f for f in fsvc.finds_fc(load_finds()) if f["id"] == event_id), None)
    if feat is None:
        raise ApiError(
            404, "find_not_found", f"unknown event_id {event_id!r}", {"event_id": event_id}
        )
    return {
        "find": feat,
        "backtrack": db.backtrack_for_event(event_id),
        "meta": make_meta(request, source="mock", synthetic=False),
    }


@router.delete(
    "/finds",
    response_model=DeleteFindsResponse,
    responses=DEMO_ONLY,
    summary="Demo reset: delete all field reports (needs DEMO_MODE=1)",
)
def delete_finds(
    request: Request,
    origin: Literal["field_report"] = Query(description="Only field_report can be deleted"),
) -> dict:
    if os.environ.get("DEMO_MODE") != "1":
        raise ApiError(403, "demo_mode_disabled", "deleting field reports needs DEMO_MODE=1")
    db = ffs.get_store()
    with db.report_lock:
        n = db.delete_field_reports()
        db.refresh_stats()
    return {"deleted": n, "meta": make_meta(request, source="mock", synthetic=False)}


@router.get(
    "/launch-stats",
    response_model=LaunchStatsResponse,
    summary="Launch-area evidence aggregated over every field-reported find's backtrack",
)
def launch_stats(request: Request) -> dict:
    st = dict(ffs.get_store().launch_stats())
    source = st.pop("source")
    st["meta"] = make_meta(request, source=source, synthetic=st["n_synthetic_finds"] > 0)
    return st


# --- validation ------------------------------------------------------------------------


@router.post(
    "/validate",
    response_model=ValidationResponse,
    responses={**NOT_FOUND, **FINDS_INVALID},
    summary="Hit rate of a simulation against that night's finds",
)
def validate(req: ValidateRequest, request: Request) -> dict:
    sim = store.get(req.simulation_id)
    night = sim.result.night
    field = _field_finds(night)
    rows = [f for f in load_finds() if f.night_of == night] + field
    body = fsvc.validate(sim.products, rows, req.types)
    synthetic = sim.result.synthetic or any(f.extra["synthetic"] for f in field)
    body.update(
        simulation_id=req.simulation_id,
        night=night.isoformat(),
        meta=make_meta(request, source="mock", synthetic=synthetic),
    )
    return body
