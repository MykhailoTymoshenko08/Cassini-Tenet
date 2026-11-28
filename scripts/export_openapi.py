"""Write docs/openapi.json from the FastAPI app. Run: uv run python scripts/export_openapi.py"""

import json
from pathlib import Path

from api.main import app

OUT = Path(__file__).resolve().parent.parent / "docs" / "openapi.json"


def render() -> str:
    return json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    OUT.write_text(render(), encoding="utf-8")
    print(f"wrote {OUT}")
