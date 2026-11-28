import { Layer, Marker, Source } from "react-map-gl/maplibre";
import type { PlanResponse } from "@/shared/api";
import { squarePolygon } from "@/shared/lib/geo";
import { CheckpointSymbol, TargetLabel } from "@/shared/ui";
import { TARGET_SECTOR_KM, marginNote } from "../lib/plan";

const FRIENDLY = "#4C8DFF";

/** Crew routes, the target sector and the road checkpoints of one plan. */
export function PlanLayers({ plan }: { plan: PlanResponse }) {
  const assignedId = plan.routes.features.find((f) => f.properties.is_assigned)?.properties.crew_id;
  const [lon, lat] = plan.target.geometry.coordinates;

  const checkpointRoutes = {
    ...plan.routes,
    features: plan.routes.features.filter((f) => !f.properties.is_assigned),
  };
  const assignedSegments = {
    ...plan.route_segments,
    features: plan.route_segments.features.filter((f) => f.properties.crew_id === assignedId),
  };
  const target = { type: "Feature" as const, properties: {}, geometry: squarePolygon(lon, lat, TARGET_SECTOR_KM) };

  return (
    <>
      <Source id="plan-routes" type="geojson" data={checkpointRoutes}>
        <Layer
          id="plan-routes-line"
          type="line"
          layout={{ "line-cap": "round", "line-join": "round" }}
          paint={{ "line-color": FRIENDLY, "line-width": 2.4, "line-opacity": 0.8 }}
        />
      </Source>
      <Source id="plan-segments" type="geojson" data={assignedSegments}>
        <Layer
          id="plan-segments-drive"
          type="line"
          filter={["==", ["get", "mode"], "drive"]}
          layout={{ "line-cap": "round", "line-join": "round" }}
          paint={{ "line-color": FRIENDLY, "line-width": 4 }}
        />
        <Layer
          id="plan-segments-walk"
          type="line"
          filter={["==", ["get", "mode"], "walk"]}
          layout={{ "line-cap": "round", "line-join": "round" }}
          paint={{ "line-color": FRIENDLY, "line-width": 3.4, "line-dasharray": [0.1, 1.8] }}
        />
      </Source>
      <Source id="plan-target" type="geojson" data={target}>
        <Layer id="plan-target-fill" type="fill" paint={{ "fill-color": "#C8102E", "fill-opacity": 0.3 }} />
        <Layer id="plan-target-line" type="line" paint={{ "line-color": "#E6E8EB", "line-width": 1.8 }} />
      </Source>

      <Marker longitude={lon} latitude={lat} anchor="center">
        <TargetLabel title={`Sector 1 · p ${plan.target.properties.p.toFixed(2)}`} note={marginNote(plan.kpi.margin_min)} />
      </Marker>
      {plan.checkpoints.features.map((c) => (
        <Marker key={c.id} longitude={c.geometry.coordinates[0]} latitude={c.geometry.coordinates[1]} anchor="center">
          <CheckpointSymbol
            rank={c.properties.rank}
            label={`CKP ${c.properties.rank} · ${Math.round(c.properties.covers_share * 100)}%${c.properties.feasible === false ? " · late" : ""}`}
            late={c.properties.feasible === false}
          />
        </Marker>
      ))}
    </>
  );
}
