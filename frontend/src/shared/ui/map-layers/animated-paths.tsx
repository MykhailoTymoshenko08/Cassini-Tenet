import { useEffect, useMemo } from "react";
import { Layer, Source, useMap } from "react-map-gl/maplibre";
import type { GeoJSONSource } from "maplibre-gl";

type Position = [number, number];

export type MovingPath = {
  coordinates: Position[];
  /** 0–1: where along the loop this path's balloon starts, so they don't move in step. */
  phase?: number;
};

type Prepared = { coords: Position[]; cum: number[]; total: number; phase: number };

function prepare(paths: MovingPath[]): Prepared[] {
  return paths
    .filter((p) => p.coordinates.length > 1)
    .map((p, i) => {
      const cum = [0];
      for (let k = 1; k < p.coordinates.length; k += 1) {
        const [x0, y0] = p.coordinates[k - 1]!;
        const [x1, y1] = p.coordinates[k]!;
        cum.push(cum[k - 1]! + Math.hypot(x1 - x0, (y1 - y0) * 1.7));
      }
      return { coords: p.coordinates, cum, total: cum[cum.length - 1]!, phase: p.phase ?? (i * 0.618) % 1 };
    });
}

/** Point at fraction `t` (0–1) of a path's length. */
function along(p: Prepared, t: number): Position {
  const d = t * p.total;
  let k = 1;
  while (k < p.cum.length - 1 && p.cum[k]! < d) k += 1;
  const d0 = p.cum[k - 1]!;
  const seg = p.cum[k]! - d0 || 1;
  const f = Math.min(1, Math.max(0, (d - d0) / seg));
  const [x0, y0] = p.coords[k - 1]!;
  const [x1, y1] = p.coords[k]!;
  return [x0 + (x1 - x0) * f, y0 + (y1 - y0) * f];
}

function reducedMotion(): boolean {
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/**
 * Paths with balloons travelling along them: faint lines for the paths, a bright dot per path
 * that loops from the first point to the last. The dots are one GeoJSON source updated on
 * animation frames (about 30 per second), so many paths stay cheap. With reduced motion the
 * dots rest at the end of their path.
 */
export function AnimatedPaths({
  id,
  paths,
  color,
  dotColor = color,
  width = 1.2,
  opacity = 0.35,
  dash,
  dotRadius = 2.4,
  periodMs = 5000,
  dots = true,
}: {
  id: string;
  paths: MovingPath[];
  color: string;
  dotColor?: string;
  width?: number;
  opacity?: number;
  /** MapLibre dash pattern in line widths, e.g. [2, 2]. */
  dash?: number[];
  dotRadius?: number;
  periodMs?: number;
  /** False draws the paths only, without balloons moving along them. */
  dots?: boolean;
}) {
  const { current: map } = useMap();
  const prepared = useMemo(() => prepare(paths), [paths]);

  const lines = useMemo(
    () => ({
      type: "FeatureCollection" as const,
      features: prepared.map((p, i) => ({
        type: "Feature" as const,
        id: i,
        properties: {},
        geometry: { type: "LineString" as const, coordinates: p.coords },
      })),
    }),
    [prepared],
  );

  const dotsAt = (t: number) => ({
    type: "FeatureCollection" as const,
    features: prepared.map((p, i) => ({
      type: "Feature" as const,
      id: i,
      properties: {},
      geometry: { type: "Point" as const, coordinates: along(p, (t + p.phase) % 1) },
    })),
  });

  useEffect(() => {
    if (!map || prepared.length === 0 || !dots) return;
    const still = reducedMotion();
    let frame = 0;
    let last = 0;
    const tick = (now: number) => {
      frame = requestAnimationFrame(tick);
      if (now - last < 33) return; // ~30 fps is plenty for drifting balloons
      last = now;
      const source = map.getSource(`${id}-dots`) as GeoJSONSource | undefined;
      source?.setData(dotsAt((now % periodMs) / periodMs));
    };
    if (still) {
      const source = map.getSource(`${id}-dots`) as GeoJSONSource | undefined;
      source?.setData(dotsAt(0.999));
      return;
    }
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
    // dotsAt only reads `prepared`.
  }, [map, id, prepared, periodMs, dots]);

  if (prepared.length === 0) return null;

  return (
    <>
      <Source id={`${id}-lines`} type="geojson" data={lines}>
        <Layer
          id={`${id}-lines`}
          type="line"
          layout={{ "line-cap": "round", "line-join": "round" }}
          paint={{
            "line-color": color,
            "line-width": width,
            "line-opacity": opacity,
            ...(dash ? { "line-dasharray": dash } : {}),
          }}
        />
      </Source>
      {dots && (
        <Source id={`${id}-dots`} type="geojson" data={dotsAt(0)}>
          <Layer
            id={`${id}-dots-glow`}
            type="circle"
            paint={{ "circle-color": dotColor, "circle-radius": dotRadius * 2.6, "circle-opacity": 0.18, "circle-blur": 0.8 }}
          />
          <Layer id={`${id}-dots`} type="circle" paint={{ "circle-color": dotColor, "circle-radius": dotRadius }} />
        </Source>
      )}
    </>
  );
}

/**
 * A gentle arc from `from` to `to` (quadratic Bézier), bent sideways by `bend`
 * (a share of the distance, signed). For drawing a path whose ends are known.
 */
export function arcPath(from: Position, to: Position, bend: number, steps = 24): Position[] {
  const [x0, y0] = from;
  const [x1, y1] = to;
  const mx = (x0 + x1) / 2;
  const my = (y0 + y1) / 2;
  // Perpendicular, with latitude scaled so the bend looks even on the map.
  const dx = x1 - x0;
  const dy = (y1 - y0) * 1.7;
  const cx = mx - dy * bend;
  const cy = my + (dx * bend) / 1.7;
  const out: Position[] = [];
  for (let i = 0; i <= steps; i += 1) {
    const t = i / steps;
    const a = (1 - t) * (1 - t);
    const b = 2 * (1 - t) * t;
    const c = t * t;
    out.push([a * x0 + b * cx + c * x1, a * y0 + b * cy + c * y1]);
  }
  return out;
}
