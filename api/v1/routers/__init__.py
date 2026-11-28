"""One router per endpoint, mounted under /api/v1."""

from fastapi import APIRouter

from api.v1.routers import (
    assimilate,
    backtrack,
    finds,
    health,
    layers,
    plan,
    scenarios,
    simulate,
)
from api.v1.schemas import ErrorResponse

ERRORS = {
    422: {"model": ErrorResponse, "description": "Invalid request"},
    500: {"model": ErrorResponse, "description": "Server bug"},
}

router = APIRouter(responses=ERRORS)
for m in (health, scenarios, simulate, assimilate, plan, backtrack, finds, layers):
    router.include_router(m.router)
