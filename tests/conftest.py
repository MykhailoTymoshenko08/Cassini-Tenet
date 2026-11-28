"""mock_only: tests that assert mock-backend behaviour (synthetic numbers, any night, mock health).

they run when MODEL_BACKEND is mock (the default) and are skipped under real / cached, which have
their own tests (test_real_backend_*, test_cached_backend_*).
"""

import os

import pytest


def pytest_configure(config):
    # never touch the developer's data/reports/finds.db; test_field_finds uses per-test files
    os.environ.setdefault("FINDS_DB", ":memory:")
    config.addinivalue_line(
        "markers", "mock_only: asserts mock-backend behaviour; skipped unless MODEL_BACKEND=mock"
    )


def pytest_collection_modifyitems(config, items):
    backend = os.environ.get("MODEL_BACKEND", "mock")
    if backend == "mock":
        return
    skip = pytest.mark.skip(reason=f"mock-only test (MODEL_BACKEND={backend})")
    for item in items:
        if "mock_only" in item.keywords:
            item.add_marker(skip)
