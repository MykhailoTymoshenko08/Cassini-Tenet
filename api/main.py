"""FastAPI entry point. Run: uv run uvicorn api.main:app --reload"""

import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from api import schemas as s
from api.providers import NightNotAvailable, get_provider
from api.routers import (
    backtrack,
    config,
    drones,
    finds,
    forecast,
    nights,
    observe,
    patrols,
    validate,
)

VERSION = "0.1.0"

app = FastAPI(title="Casinni", version=VERSION, description="See docs/api.md for the contract.")

app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(
    CORSMiddleware,
    # comma-separated list, e.g. CORS_ORIGINS=http://localhost:5173
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (config, nights, forecast, observe, patrols, backtrack, drones, validate, finds):
    app.include_router(r.router, prefix="/api")


@app.exception_handler(NightNotAvailable)
def _night_not_available(_: Request, exc: NightNotAvailable) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.get("/api/health", response_model=s.Health, tags=["config"])
def health() -> s.Health:
    return s.Health(status="ok", version=VERSION, provider=get_provider().name)
