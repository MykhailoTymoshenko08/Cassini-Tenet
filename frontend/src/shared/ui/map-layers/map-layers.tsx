import { Layer, Source } from "react-map-gl/maplibre";
import type { ContourCollection, HeatmapCollection } from "@/shared/api";
import { circlePolygon } from "@/shared/lib/geo";

export type Tone = "hostile" | "friendly";

function visibility(visible: boolean) {
  return { visibility: visible ? ("visible" as const) : ("none" as const) };
}

const TONES = {
  hostile: { main: "#C8102E", soft: "#C8102E", heat: "200, 16, 46" },
  friendly: { main: "#4C8DFF", soft: "#9CC0FF", heat: "76, 141, 255" },
} as const;

/**
 * Landing (or launch) zones 50 / 80 / 95%: 95% dashed outline, 80% the main
 * line with a light fill, 50% a brighter inner fill. Fills stack, as on paper.
 */
export function ContourLayers({
  id,
  data,
  tone = "hostile",
  visible = true,
}: {
  id: string;
  data: ContourCollection;
  tone?: Tone;
  visible?: boolean;
}) {
  const c = TONES[tone];
  const layout = visibility(visible);
  return (
    <Source id={id} type="geojson" data={data}>
      <Layer
        id={`${id}-fill-80`}
        type="fill"
        layout={layout}
        filter={["==", ["get", "level"], 0.8]}
        paint={{ "fill-color": c.main, "fill-opacity": 0.08 }}
      />
      <Layer
        id={`${id}-fill-50`}
        type="fill"
        layout={layout}
        filter={["==", ["get", "level"], 0.5]}
        paint={{ "fill-color": c.main, "fill-opacity": 0.16 }}
      />
      <Layer
        id={`${id}-line-95`}
        type="line"
        layout={layout}
        filter={["==", ["get", "level"], 0.95]}
        paint={{ "line-color": c.main, "line-opacity": 0.7, "line-width": 1.3, "line-dasharray": [4.5, 4] }}
      />
      <Layer
        id={`${id}-line-80`}
        type="line"
        layout={layout}
        filter={["==", ["get", "level"], 0.8]}
        paint={{ "line-color": c.main, "line-width": 2.2 }}
      />
      <Layer
        id={`${id}-line-50`}
        type="line"
        layout={layout}
        filter={["==", ["get", "level"], 0.5]}
        paint={{ "line-color": c.soft, "line-width": 1.5 }}
      />
    </Source>
  );
}

export function HeatLayer({
  id,
  data,
  tone = "hostile",
  visible = true,
}: {
  id: string;
  data: HeatmapCollection;
  tone?: Tone;
  visible?: boolean;
}) {
  const rgb = TONES[tone].heat;
  const layout = visibility(visible);
  return (
    <Source id={id} type="geojson" data={data}>
      <Layer
        id={`${id}-heat`}
        type="heatmap"
        layout={layout}
        paint={{
          "heatmap-weight": ["get", "intensity"],
          "heatmap-intensity": ["interpolate", ["linear"], ["zoom"], 6, 0.6, 11, 1.6],
          "heatmap-radius": ["interpolate", ["linear"], ["zoom"], 6, 10, 9, 24, 12, 50],
          "heatmap-opacity": 0.75,
          "heatmap-color": [
            "interpolate",
            ["linear"],
            ["heatmap-density"],
            0,
            `rgba(${rgb}, 0)`,
            0.2,
            `rgba(${rgb}, 0.12)`,
            0.5,
            `rgba(${rgb}, 0.3)`,
            1,
            `rgba(${rgb}, 0.55)`,
          ],
        }}
      />
    </Source>
  );
}

type PointCollection = {
  type: "FeatureCollection";
  features: { type: "Feature"; geometry: { type: "Point"; coordinates: [number, number] } }[];
};

/** Individual simulated balloons (or traced-back launch points). */
export function PointsLayer({
  id,
  data,
  tone = "hostile",
  opacity = 0.45,
  radius = 1.5,
  visible = true,
}: {
  id: string;
  data: PointCollection;
  tone?: Tone;
  opacity?: number;
  radius?: number;
  visible?: boolean;
}) {
  const layout = visibility(visible);
  return (
    <Source id={id} type="geojson" data={data}>
      <Layer
        id={`${id}-points`}
        type="circle"
        layout={layout}
        paint={{
          "circle-color": TONES[tone].soft,
          "circle-opacity": opacity,
          "circle-radius": ["interpolate", ["linear"], ["zoom"], 7, radius, 12, radius * 2],
        }}
      />
    </Source>
  );
}

/** A circle on the ground, e.g. the airport buffer or a radar error circle. */
export function CircleZone({
  id,
  lon,
  lat,
  radiusKm,
  color,
  fillOpacity = 0,
  lineOpacity = 1,
  lineWidth = 1.6,
  dash,
}: {
  id: string;
  lon: number;
  lat: number;
  radiusKm: number;
  color: string;
  fillOpacity?: number;
  lineOpacity?: number;
  lineWidth?: number;
  dash?: number[];
}) {
  const data = { type: "Feature" as const, properties: {}, geometry: circlePolygon(lon, lat, radiusKm) };
  return (
    <Source id={id} type="geojson" data={data}>
      <Layer id={`${id}-fill`} type="fill" paint={{ "fill-color": color, "fill-opacity": fillOpacity }} />
      <Layer
        id={`${id}-line`}
        type="line"
        paint={{
          "line-color": color,
          "line-opacity": lineOpacity,
          "line-width": lineWidth,
          ...(dash ? { "line-dasharray": dash } : {}),
        }}
      />
    </Source>
  );
}
