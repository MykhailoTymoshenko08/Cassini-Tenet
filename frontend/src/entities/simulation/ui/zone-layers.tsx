import type { AssimilationResponse, SimulationResponse } from "@/shared/api";
import { ContourLayers, HeatLayer, PointsLayer } from "@/shared/ui";

export type ZoneLayerToggles = { heat?: boolean; contours?: boolean; particles?: boolean };

/**
 * Landing density, zones 50 / 80 / 95% and individual balloons of one simulation.
 * Layers stay mounted and are hidden instead, so their drawing order never changes.
 */
export function ZoneLayers({
  id,
  data,
  show = { heat: true, contours: true, particles: false },
  visible = true,
}: {
  id: string;
  data: SimulationResponse | AssimilationResponse;
  show?: ZoneLayerToggles;
  visible?: boolean;
}) {
  return (
    <>
      <HeatLayer id={`${id}-heat`} data={data.heatmap} visible={visible && !!show.heat} />
      <PointsLayer id={`${id}-particles`} data={data.particles} visible={visible && !!show.particles} />
      <ContourLayers id={`${id}-contours`} data={data.contours} visible={visible && !!show.contours} />
    </>
  );
}
