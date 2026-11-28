import { Marker } from "react-map-gl/maplibre";
import type { BacktrackResponse } from "@/shared/api";
import { CircleZone, ContourLayers, HotspotSymbol, PointsLayer } from "@/shared/ui";
import { BacktracePaths } from "./backtrace-paths";

/** Traced-back launch points, balloons moving back to them, launch areas 50 / 80 / 95% and the top hotspots, in blue. */
export function BacktrackLayers({ data }: { data: BacktrackResponse }) {
  return (
    <>
      <PointsLayer id="launch-points" data={data.launch_points} tone="friendly" opacity={0.45} radius={1.4} />
      <BacktracePaths data={data} />
      <ContourLayers id="launch-contours" data={data.launch_contours} tone="friendly" />
      {data.top_hotspots.map((h) => (
        <CircleZone
          key={h.rank}
          id={`hotspot-${h.rank}`}
          lon={h.lon}
          lat={h.lat}
          radiusKm={h.radius_km}
          color="#4C8DFF"
          fillOpacity={0.07}
          lineWidth={1.6}
        />
      ))}
      {data.top_hotspots.map((h) => (
        <Marker key={h.rank} longitude={h.lon} latitude={h.lat} anchor="center">
          <HotspotSymbol rank={h.rank} label={`${Math.round(h.share * 100)}%`} />
        </Marker>
      ))}
    </>
  );
}
