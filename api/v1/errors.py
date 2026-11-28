"""One error shape for every response: {"error": {"code", "message", "details"}}."""

from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from api.v1.services import BackendNotAvailable
from api.v1.services.model_adapter import NightNotAvailable
from core.history.finds import FindsFormatError

log = logging.getLogger(__name__)

HTTP_CODES = {
    400: "bad_request",
    404: "not_found",
    405: "method_not_allowed",
    422: "validation_error",
    501: "not_implemented",
}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details=None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details


def error_body(code: str, message: str, details=None) -> dict:
    return {"error": {"code": code, "message": message, "details": details}}


def _resp(request: Request, status: int, body: dict) -> JSONResponse:
    rid = getattr(request.state, "request_id", None)
    headers = {"X-Request-ID": rid} if rid else None
    return JSONResponse(status_code=status, content=jsonable_encoder(body), headers=headers)


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(request: Request, exc: ApiError):
        return _resp(request, exc.status, error_body(exc.code, exc.message, exc.details))

    @app.exception_handler(BackendNotAvailable)
    async def _backend(request: Request, exc: BackendNotAvailable):
        return _resp(request, 501, error_body("backend_not_available", str(exc)))

    @app.exception_handler(NightNotAvailable)
    async def _night(request: Request, exc: NightNotAvailable):
        return _resp(request, 404, error_body("night_not_available", str(exc)))

    @app.exception_handler(FindsFormatError)
    async def _finds(request: Request, exc: FindsFormatError):
        return _resp(request, 503, error_body("finds_dataset_invalid", str(exc)))

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        details = [
            {"loc": list(e.get("loc", [])), "msg": e.get("msg"), "type": e.get("type")}
            for e in exc.errors()
        ]
        return _resp(request, 422, error_body("validation_error", "invalid request", details))

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        code = HTTP_CODES.get(exc.status_code, f"http_{exc.status_code}")
        return _resp(request, exc.status_code, error_body(code, str(exc.detail)))

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception):
        log.exception("unhandled error")
        return _resp(request, 500, error_body("internal_error", "internal server error"))
