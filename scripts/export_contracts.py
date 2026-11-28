"""Regenerate the frontend contract files from the running app and its mocks.

Writes:
  contracts/openapi.json           OpenAPI 3 schema exported from FastAPI
  contracts/examples/*.json        real request/response pairs (demo flow on 2025-10-04,
                                   n_particles=200 to keep files small; finds from
                                   tests/fixtures/finds_sample.csv, which is SAMPLE data;
                                   field reports go to a throw-away SQLite file with the
                                   clock frozen at EXAMPLE_NOW, so the files are stable)
  contracts/types.ts               TypeScript types (needs npx; skipped with --no-types)

Run: uv run python scripts/export_contracts.py [--no-types]
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

from api.main import app
from api.v1 import PREFIX
from api.v1.services import field_finds
from core.config import load_params

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "contracts"
EXAMPLES = OUT / "examples"
OPENAPI = OUT / "openapi.json"
TYPES = OUT / "types.ts"
DEMO_NIGHT = "2025-10-04"
EXAMPLE_PARTICLES = 200  # server default stays 2000
SAMPLE_FINDS = ROOT / "tests" / "fixtures" / "finds_sample.csv"
EXAMPLE_NOW = datetime.fromisoformat("2025-10-05T00:30:00+03:00")  # "now" for field reports


def render_openapi() -> str:
    return json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"


def _call(client: TestClient, name: str, method: str, path: str, body=None) -> tuple[dict, dict]:
    r = client.request(
        method, PREFIX + path, json=body, headers={"X-Request-ID": f"example-{name}"}
    )
    req = {"method": method, "path": PREFIX + path}
    if body is not None:
        req["body"] = body
    return req, {"status": r.status_code, "body": r.json()}


def build_examples() -> dict[str, tuple[dict, dict]]:
    """name -> (request, response). Follows the demo flow, so ids chain between calls."""
    old = {k: os.environ.get(k) for k in ("FINDS_CSV", "FINDS_DB")}
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["FINDS_CSV"] = str(SAMPLE_FINDS)
        os.environ["FINDS_DB"] = str(Path(tmp) / "finds.db")
        field_finds.reset_store()
        field_finds.set_clock(lambda: EXAMPLE_NOW)
        try:
            return _build_examples()
        finally:
            field_finds.set_clock(None)
            field_finds.reset_store()
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


def _build_examples() -> dict[str, tuple[dict, dict]]:
    client = TestClient(app, raise_server_exceptions=True)
    ex: dict[str, tuple[dict, dict]] = {}
    ex["health"] = _call(client, "health", "GET", "/health")
    ex["scenarios"] = _call(client, "scenarios", "GET", "/scenarios")
    ex["layers_landcover"] = _call(client, "layers_landcover", "GET", "/layers/landcover")

    ex["simulate"] = _call(
        client, "simulate", "POST", "/simulate",
        {"night": DEMO_NIGHT, "n_particles": EXAMPLE_PARTICLES},
    )  # fmt: skip
    sim_id = ex["simulate"][1]["body"]["simulation_id"]

    obs = load_params()["scenario"]["demo_observations"][DEMO_NIGHT]  # same as GET /scenarios
    ex["assimilate"] = _call(
        client, "assimilate", "POST", "/assimilate", {"simulation_id": sim_id, "observation": obs}
    )
    post_id = ex["assimilate"][1]["body"]["simulation_id"]

    sc = load_params()["scenario"]
    crews = [{"id": c["id"], "lat": c["lat"], "lon": c["lon"]} for c in sc["crews"]]
    ex["plan"] = _call(
        client, "plan", "POST", "/plan",
        {"simulation_id": post_id, "crews": crews, "n_checkpoints": 3, "target_level": 0.8},
    )  # fmt: skip

    lon, lat = ex["plan"][1]["body"]["target"]["geometry"]["coordinates"]
    landed = sorted(
        f["properties"]["landed_at"] for f in ex["assimilate"][1]["body"]["particles"]["features"]
    )
    find = {"lat": lat, "lon": lon, "time": landed[len(landed) // 2]}
    ex["backtrack"] = _call(
        client, "backtrack", "POST", "/backtrack", {"find": find, "n_particles": EXAMPLE_PARTICLES}
    )
    ex["finds"] = _call(client, "finds", "GET", f"/finds?night={DEMO_NIGHT}")
    ex["validate"] = _call(client, "validate", "POST", "/validate", {"simulation_id": sim_id})

    # field reports ("Report find"): phone GNSS fix, then the /scenarios demo map click
    gnss = {
        "lat": 54.3312, "lon": 25.2954, "time": "2025-10-05T00:22:00+03:00", "accuracy_m": 6.5,
        "position_source": "gnss", "type": "balloon", "packs": 1000,
        "notes": "Box under a pine, balloon torn", "client_request_id": "example-gnss-0001",
    }  # fmt: skip
    ex["finds_report_gnss"] = _call(client, "finds_report_gnss", "POST", "/finds", gnss)
    demo = next(n["demo_find"] for n in ex["scenarios"][1]["body"]["nights"] if n["demo_find"])
    click = {
        **{k: v for k, v in demo.items() if v is not None},
        "client_request_id": "example-demo-0001",
    }
    ex["finds_report_map_click"] = _call(client, "finds_report_map_click", "POST", "/finds", click)
    ex["finds_field_report"] = _call(
        client, "finds_field_report", "GET", "/finds?origin=field_report"
    )
    eid = ex["finds_report_gnss"][1]["body"]["find"]["id"]
    ex["find_detail"] = _call(client, "find_detail", "GET", f"/finds/{eid}")
    ex["launch_stats"] = _call(client, "launch_stats", "GET", "/launch-stats")

    ex["error_404"] = _call(
        client, "error_404", "POST", "/plan", {"simulation_id": "sim_unknown", "crews": crews}
    )
    ex["error_422"] = _call(client, "error_422", "POST", "/simulate", {"night": "04.10.2025"})
    return ex


_NUM_ARRAY = re.compile(r"\[\s+([-+\d.eE]+(?:,\s+[-+\d.eE]+)*)\s+\]")


def _dump(obj) -> str:
    """Indented JSON with numeric arrays ([lon, lat]) kept on one line."""
    s = json.dumps(obj, indent=2, ensure_ascii=False)
    return _NUM_ARRAY.sub(lambda m: "[" + re.sub(r",\s+", ", ", m.group(1)) + "]", s) + "\n"


def write_types() -> str:
    npx = shutil.which("npx")
    if not npx:
        return "skipped contracts/types.ts (npx not found)"
    cmd = [npx, "--yes", "openapi-typescript@7", str(OPENAPI), "-o", str(TYPES)]
    r = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if r.returncode != 0:
        return f"FAILED contracts/types.ts: {r.stderr.strip()[-500:]}"
    return f"wrote {TYPES.relative_to(ROOT)}"


def main(argv: list[str]) -> None:
    EXAMPLES.mkdir(parents=True, exist_ok=True)
    OPENAPI.write_text(render_openapi(), encoding="utf-8")
    print(f"wrote {OPENAPI.relative_to(ROOT)}")
    for name, (req, resp) in build_examples().items():
        (EXAMPLES / f"{name}.request.json").write_text(_dump(req), encoding="utf-8")
        (EXAMPLES / f"{name}.response.json").write_text(_dump(resp), encoding="utf-8")
        size = (EXAMPLES / f"{name}.response.json").stat().st_size
        print(f"wrote contracts/examples/{name}.{{request,response}}.json  "
              f"status={resp['status']}  {size / 1024:.0f} KB")  # fmt: skip
    if "--no-types" not in argv:
        print(write_types())


if __name__ == "__main__":
    main(sys.argv[1:])
