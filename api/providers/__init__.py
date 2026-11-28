"""Provider selection. CASINNI_PROVIDER=mock (default; only option until models exist)."""

import os
from functools import lru_cache

from api.providers.base import NightNotAvailable, Provider


@lru_cache(maxsize=1)
def get_provider() -> Provider:
    name = os.environ.get("CASINNI_PROVIDER", "mock")
    if name == "mock":
        from api.providers.mock import MockProvider

        return MockProvider()
    raise ValueError(f"unknown CASINNI_PROVIDER={name!r}")


__all__ = ["NightNotAvailable", "Provider", "get_provider"]
