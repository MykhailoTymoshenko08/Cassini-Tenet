"""DriftWatch API v1. Contract docs: docs/CONTRACTS.md. Source of truth: api/v1/schemas/."""

from importlib.metadata import PackageNotFoundError, version

API_VERSION = "1.0"
PREFIX = "/api/v1"

try:
    SERVICE_VERSION = version("casinni")
except PackageNotFoundError:  # running from a source tree without install
    SERVICE_VERSION = "0.0.0"
