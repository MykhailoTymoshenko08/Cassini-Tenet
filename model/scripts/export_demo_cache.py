"""precompute the 2025-10-04 demo scenario for MODEL_BACKEND=cached (deploys without ERA5 / RAM).

scenario: /simulate (seed 42) -> /assimilate mark 1 -> mark 2 -> last contact (start of descent;
typical radar seed 102 from data/out/radar_track_validation_20251004.json) -> /backtrack from that case's true landing, found 1 h after landing.
writes demo_cache/20251004/:
  manifest.json       requests of each step (frontend can replay them) + file index
  results/*.json      adapter-level SimulationResult (particles, contours, params) served by the cache
  responses/*.json    full api responses of the real backend (reference for the frontend and tests)

usage: uv run python model/scripts/export_demo_cache.py   (needs data/era5 + data/out/radar_track_validation_20251004.json,
       written by model/scripts/check_radar_track.py)
"""

from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ["MODEL_BACKEND"] = "real"
from model import config as cfg  # noqa: E402

PRIOR_SEED = cfg.SEED_SIMULATE  # = api default seed (params.yaml balloon.default_seeds)
BACKTRACK_SEED = cfg.SEED_BACKTRACK

NIGHT = "2025-10-04"
OUT = ROOT / "demo_cache" / NIGHT.replace("-", "")


def _dump(path: Path, obj) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, separators=(",", ":")))
    return path.stat().st_size


def main() -> int:
    from fastapi.testclient import TestClient

    from api.main import app
    from api.v1.services.model_adapter import result_to_json
    from api.v1.store import store
    from model.wind import from_epoch, to_epoch

    typ = json.loads((ROOT / "data/out/radar_track_validation_20251004.json").read_text())["demo"]
    client = TestClient(app)
    steps, sizes = [], {}

    def call(name: str, path: str, req: dict, sid_key: str | None = "simulation_id") -> dict:
        r = client.post(f"/api/v1/{path}", json=req)
        assert r.status_code == 200, r.text
        body = r.json()
        sizes[f"responses/{name}.json"] = _dump(OUT / "responses" / f"{name}.json", body)
        step = {"name": name, "endpoint": f"/api/v1/{path}", "request": req, "response": f"responses/{name}.json"}
        if sid_key:
            res = store.get(body[sid_key]).result
            sizes[f"results/{name}.json"] = _dump(OUT / "results" / f"{name}.json", result_to_json(res))
            step["result"] = f"results/{name}.json"
        steps.append(step)
        print(f"{name}: {path} ok ({len(r.content) / 1e6:.2f} MB)")
        return body

    body = call("simulate", "simulate", {"night": NIGHT, "n_particles": 5000, "seed": PRIOR_SEED})
    parent = body["simulation_id"]
    for i, m in enumerate(typ["marks"], 1):
        body = call(f"assimilate_{i}", "assimilate", {"simulation_id": parent, "observation": m})
        print(f"  zone80 {body['before_after']}")
        parent = body["simulation_id"]

    lon, lat = typ["truth_landing"]
    find = {"lat": lat, "lon": lon, "time": from_epoch(to_epoch(typ["truth_landing_time"]) + 3600)}
    r = client.post("/api/v1/backtrack", json={"find": find, "seed": BACKTRACK_SEED})
    assert r.status_code == 200, r.text
    sizes["responses/backtrack.json"] = _dump(OUT / "responses" / "backtrack.json", r.json())
    # the backtrack router does not store results: rebuild the adapter result (model cache makes it instant)
    from datetime import datetime as _dt

    from api.v1.schemas import Find
    from api.v1.services.model_adapter import RealModelAdapter

    f = Find(lat=lat, lon=lon, time=_dt.fromisoformat(find["time"]))
    res = RealModelAdapter().backtrack(f, 0, BACKTRACK_SEED)
    sizes["results/backtrack.json"] = _dump(OUT / "results" / "backtrack.json", result_to_json(res))
    steps.append({"name": "backtrack", "endpoint": "/api/v1/backtrack",
                  "request": {"find": find, "seed": BACKTRACK_SEED},
                  "response": "responses/backtrack.json", "result": "results/backtrack.json"})
    print(f"backtrack: ok, area80 {res.params['area80_km2']} km²")

    manifest = {
        "night": NIGHT, "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "description": "precomputed real-model demo: simulate -> synthetic radar marks 1, 2 and last contact "
                       "(start of descent) -> backtrack",
        "radar_seed": typ["radar_seed"], "prior_seed": PRIOR_SEED, "synthetic_radar": True,
        "steps": steps,
    }
    sizes["manifest.json"] = _dump(OUT / "manifest.json", manifest)
    total = sum(sizes.values())
    for k, v in sorted(sizes.items()):
        print(f"  {k}: {v / 1e6:.2f} MB")
    print(f"total {total / 1e6:.2f} MB -> {OUT}")
    return 0 if total < 10e6 else 1


if __name__ == "__main__":
    sys.exit(main())
