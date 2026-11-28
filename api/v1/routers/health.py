from fastapi import APIRouter, Request

from api.v1 import SERVICE_VERSION
from api.v1.meta import make_meta
from api.v1.schemas import Health
from api.v1.services.landcover import get_landcover_service, landcover_backend
from api.v1.services.model_adapter import backend_source, model_backend
from api.v1.services.routing import get_routing_service, routing_backend

router = APIRouter(tags=["reference"])


@router.get("/health", response_model=Health, summary="Liveness and active backends")
def health(request: Request) -> dict:
    backends = {
        "model_backend": model_backend(),
        "routing_backend": routing_backend(),
        "landcover_backend": (
            get_landcover_service().name if landcover_backend() == "corine" else landcover_backend()
        ),
    }
    source = backend_source()  # provenance of the trajectory model this server runs
    return {
        "status": "ok",
        **backends,
        "routing_status": get_routing_service().status
        if routing_backend() == "osm"
        else "unavailable",
        "version": SERVICE_VERSION,
        "meta": make_meta(request, source=source, synthetic=False),
    }
