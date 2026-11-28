"""numbers for the landing page, from the demo scenario (demo_cache) and ERA5 - nothing typed by hand.

writes frontend/src/pages/landing/model/demo-numbers.json. the plan (crew vs collector) is computed
through the api with the cached model + real OSM routing when data/roads/demo_roads.pkl exists;
otherwise plan is null and the landing leaves those numbers out.
usage: uv run python model/scripts/export_landing_numbers.py
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ["MODEL_BACKEND"] = "cached"
from model import config as cfg  # noqa: E402

DEMO = ROOT / "demo_cache" / "20251004"
OUT = ROOT / "frontend" / "src" / "pages" / "landing" / "model" / "demo-numbers.json"
WIND_HEIGHTS_M = (1500.0, 2500.0, 3500.0, 4500.0, 5500.0)


def compass(deg: float) -> str:
    names = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"]
    return names[int(((deg % 360) + 22.5) // 45) % 8]


def night_wind(night: str) -> dict:
    """vector-mean wind over the launch band -> landing area, 1.5-5.5 km, hourly 17:00-04:00 local."""
    from model.wind import get_wind_field

    wf = get_wind_field()
    tz = ZoneInfo(cfg.LOCAL_TZ)
    d = datetime.fromisoformat(night).replace(hour=17, tzinfo=tz)
    hours = [d + timedelta(hours=k) for k in range(12)]
    lon, lat = np.meshgrid(np.linspace(23.8, 26.9, 8), np.linspace(53.8, 55.5, 6))
    lon, lat = lon.ravel(), lat.ravel()
    u_all, v_all = [], []
    for t in hours:
        for h in WIND_HEIGHTS_M:
            u, v = wf.uv(np.full(lon.size, t.timestamp()), np.full(lon.size, h), lon, lat)
            u_all.append(u), v_all.append(v)
    u, v = float(np.mean(u_all)), float(np.mean(v_all))
    frm = (np.degrees(np.arctan2(u, v)) + 180) % 360
    return {"from_deg": round(float(frm)), "from_compass": compass(frm), "speed_ms": round(float(np.hypot(u, v)), 1),
            "heights_km": [1.5, 5.5], "hours_local": ["17:00", "04:00"]}


def local_hm(iso: str) -> str:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(ZoneInfo(cfg.LOCAL_TZ)).strftime("%H:%M")


def area(body: dict, level: float, key: str = "contours") -> float:
    return next(f["properties"]["area_km2"] for f in body[key]["features"] if f["properties"]["level"] == level)


def plan_numbers(sim_req: dict, track: list[dict]) -> dict | None:
    if not (ROOT / load_params()["routing"]["graph_path"]).exists():
        return None
    os.environ["ROUTING_BACKEND"] = "osm"
    from fastapi.testclient import TestClient

    from api.main import app
    from api.v1.services.routing import get_routing_service

    get_routing_service().ensure_loaded()
    c = TestClient(app)
    sc = c.get("/api/v1/scenarios").json()
    d = sc["defaults"]
    pid = c.post("/api/v1/simulate", json=sim_req).json()["simulation_id"]
    for o in track:
        pid = c.post("/api/v1/assimilate", json={"simulation_id": pid, "observation": o}).json()["simulation_id"]
    crews = [{k: x[k] for k in ("id", "lat", "lon", "synthetic")} for x in sc["crews"]]
    p = c.post("/api/v1/plan", json={"simulation_id": pid, "crews": crews, "n_checkpoints": d["n_checkpoints"],
                                     "target_level": d["target_level"], "staging": "stations"}).json()
    lead = next(r["properties"] for r in p["routes"]["features"] if r["properties"]["is_assigned"])
    k = p["kpi"]
    return {"routing": p["meta"]["source"] if p["meta"]["source"] == "mock" else "osm",
            "crew_eta_min": round(lead["eta_min"]), "crew_drive_min": round(lead["drive_min"]),
            "crew_walk_min": round(lead["walk_min"]), "collector_eta_min": round(p["collector_eta_min"]),
            "n_checkpoints": len(p["checkpoints"]["features"]), "feasible_checkpoints": k["feasible_checkpoints"],
            "coverage": round(k["checkpoints_coverage"], 2), "target_level": d["target_level"]}


def load_params():
    from core.config import load_params as lp

    return lp()


def main() -> int:
    from model.backtrack import nearest_by_town
    from model.simulate import border_distance_km

    m = json.loads((DEMO / "manifest.json").read_text())
    st = {s["name"]: s for s in m["steps"]}
    resp = {k: json.loads((DEMO / v["response"]).read_text()) for k, v in st.items()}
    res = {k: json.loads((DEMO / v["result"]).read_text()) for k, v in st.items() if v.get("result")}
    sim = resp["simulate"]
    track = [st[f"assimilate_{i}"]["request"]["observation"] for i in (1, 2, 3)]
    a = [resp[f"assimilate_{i}"] for i in (1, 2, 3)]
    bt, btp = resp["backtrack"], res["backtrack"]["params"]
    clon, clat = btp["launch_centroid"]
    town = nearest_by_town(clon, clat)
    plan = plan_numbers(st["simulate"]["request"], track)
    find_local = None
    if plan:
        t_lost = datetime.fromisoformat(track[-1]["time"].replace("Z", "+00:00"))
        find_local = (t_lost + timedelta(minutes=plan["crew_eta_min"])).astimezone(ZoneInfo(cfg.LOCAL_TZ)).strftime("%H:%M")
    out = {
        "source": "generated by model/scripts/export_landing_numbers.py from demo_cache/20251004 and ERA5",
        "night": m["night"],
        "n_balloons": sim["n_particles"],
        "launch_window_local": res["simulate"]["params"]["launch_window_local"],
        "zone80_km2": round(area(sim, 0.8)),
        "airport_risk_pct": round(100 * sim["stats"]["airport_risk"]["probability"], 1),
        "airport_buffer_km": sim["stats"]["airport_risk"]["buffer_km"],
        "share_lithuania_pct": round(100 * sim["stats"]["share_in_lithuania"]),
        "wind": night_wind(m["night"]),
        "contacts": [{"time_local": local_hm(o["time"]), "sigma_km": o["sigma_km"], "last_contact": bool(o.get("last_contact")),
                      "zone80_after_km2": round(area(x, 0.8)), "core50_after_km2": round(area(x, 0.5))}
                     for o, x in zip(track, a, strict=True)],
        "plan": plan,
        "find_time_local": find_local,
        # share of ALL backward trajectories that start in belarus (the api keeps only those, so its
        # share_in_belarus is 1 by construction)
        "backtrack": {"share_belarus_pct": round(100 * btp["share_in_belarus_all"]),
                      "zone80_km2": round(area(bt, 0.8, "launch_contours")),
                      "centroid_border_km": round(float(border_distance_km(np.array([clon]), np.array([clat]))[0])),
                      "nearest_town": town["name"] if town else None,
                      "nearest_town_km": round(town["distance_km"]) if town else None},
    }
    OUT.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(out, indent=2, ensure_ascii=False))
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
