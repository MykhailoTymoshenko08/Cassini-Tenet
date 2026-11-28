"""Load project parameters from config/params.yaml."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PARAMS = ROOT / "config" / "params.yaml"


@lru_cache(maxsize=4)
def load_params(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Return the parameter dict. Override the file with CASINNI_PARAMS env var."""
    p = Path(path or os.environ.get("CASINNI_PARAMS", DEFAULT_PARAMS))
    with p.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def data_path(key: str) -> Path:
    """Resolve a `paths.<key>` entry relative to the repo root."""
    return ROOT / load_params()["paths"][key]
