"""FastAPI entry point. Run: uv run uvicorn api.main:app --reload"""

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from api.routers import backtrack, drones, forecast, observe, patrols, validate
from core.config import load_params

app = FastAPI(title="Casinni", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    # comma-separated list, e.g. CORS_ORIGINS=http://localhost:5173
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)

for r in (forecast, patrols, backtrack, drones, validate, observe):
    app.include_router(r.router, prefix="/api")


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "aoi": load_params()["aoi"]}
