import { Marker } from "react-map-gl/maplibre";
import type { FindFeature } from "@/shared/api";
import { FindSymbol } from "@/shared/ui";
import { positionKind } from "../lib/find";

/** Finds with a position; filled diamond = geocoded, dashed = approximate. */
export function FindMarkers({ finds, hideId }: { finds: FindFeature[]; hideId?: string }) {
  return (
    <>
      {finds.map((f) => {
        if (!f.geometry || f.properties.event_id === hideId) return null;
        const [lon, lat] = f.geometry.coordinates;
        return (
          <Marker key={f.id} longitude={lon} latitude={lat} anchor="center">
            <FindSymbol exact={positionKind(f) === "exact"} />
          </Marker>
        );
      })}
    </>
  );
}
