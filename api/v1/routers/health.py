from fastapi import APIRouter, Request

from api.v1 import SERVICE_VERSION
from api.v1.meta import make_meta
from api.v1.schemas import Health
from api.v1.services.landcover import landcover_backend
from api.v1.services.model_adapter import model_backend
from api.v1.services.routing import routing_backend

router = APIRouter(tags=["reference"])


@router.get("/health", response_model=Health, summary="Liveness and active backends")
def health(request: Request) -> dict:
    backends = {
        "model_backend": model_backend(),
        "routing_backend": routing_backend(),
        "landcover_backend": landcover_backend(),
    }
    source = "mock" if "mock" in backends.values() else "model"
    return {
        "status": "ok",
        **backends,
        "version": SERVICE_VERSION,
        "meta": make_meta(request, source=source, synthetic=False),
    }
