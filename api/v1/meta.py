"""Request ids and the `meta` object every response carries."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime

from fastapi import Request

from api.v1 import API_VERSION

_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def request_id_from(header: str | None) -> str:
    """Use the client's X-Request-ID when it is safe, else a new one."""
    if header and _SAFE_ID.match(header):
        return header
    return uuid.uuid4().hex


def make_meta(request: Request, *, source: str, synthetic: bool, warnings=None) -> dict:
    result = {
        "request_id": getattr(request.state, "request_id", None) or uuid.uuid4().hex,
        "generated_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "source": source,
        "api_version": API_VERSION,
        "synthetic": bool(synthetic),
    }
    if warnings:
        result["warnings"] = list(warnings)
    return result
