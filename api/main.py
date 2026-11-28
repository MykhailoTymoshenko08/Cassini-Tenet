"""FastAPI entry point. Run: uv run uvicorn api.main:app --reload"""

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from api.v1 import PREFIX, SERVICE_VERSION, errors
from api.v1.meta import request_id_from
from api.v1.routers import router as v1_router

VERSION = SERVICE_VERSION
DEFAULT_CORS = "http://localhost:3000,http://localhost:5173"

@asynccontextmanager
async def lifespan(_app: FastAPI):
    if os.environ.get("MODEL_BACKEND", "mock") == "real":
        from api.v1.services.model_adapter import warm_up_real_model

        warm_up_real_model()  # background thread: demo night ready before the first request
    yield


app = FastAPI(
    lifespan=lifespan,
    title="DriftWatch API",
    version=VERSION,
    description="Contraband balloon landing zones, interception planning, back-tracking. "
    "Contract: docs/CONTRACTS.md. All responses carry `meta`; errors use "
    '`{"error": {"code", "message", "details"}}`.',
)

app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(
    CORSMiddleware,
    # comma-separated list; "*" allows any origin
    allow_origins=[o.strip() for o in os.environ.get("CORS_ORIGINS", DEFAULT_CORS).split(",")],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)


@app.middleware("http")
async def request_id(request: Request, call_next):
    request.state.request_id = request_id_from(request.headers.get("X-Request-ID"))
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.request_id
    return response


errors.install(app)
app.include_router(v1_router, prefix=PREFIX)
