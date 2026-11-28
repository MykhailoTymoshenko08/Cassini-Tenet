import { useMemo } from "react";
import type { BacktrackResponse } from "@/shared/api";
import { AnimatedPaths, arcPath, type MovingPath } from "@/shared/ui";

/** How many traced-back balloons to draw; enough to read as a fan, few enough to stay cheap. */
const MAX_PATHS = 36;

/**
 * "Back to the source": balloons travelling from the find back to their launch points.
 * Both ends come from /backtrack (the find and its launch-point samples, evenly picked);
 * the line between them is drawn as a gentle arc, since the API returns no path geometry.
 */
export function BacktracePaths({ data }: { data: BacktrackResponse }) {
  const paths = useMemo<MovingPath[]>(() => {
    const points = data.launch_points.features;
    if (points.length === 0) return [];
    const step = Math.max(1, Math.floor(points.length / MAX_PATHS));
    const from: [number, number] = [data.find.lon, data.find.lat];
    const out: MovingPath[] = [];
    for (let i = 0; i < points.length && out.length < MAX_PATHS; i += step) {
      const p = points[i]!;
      // A fixed bend per launch point, so the fan looks the same on every render.
      const bend = (((p.properties.id * 37) % 100) / 100 - 0.5) * 0.3;
      out.push({ coordinates: arcPath(from, p.geometry.coordinates, bend), phase: (out.length * 0.618) % 1 });
    }
    return out;
  }, [data]);

  return (
    <AnimatedPaths
      id="backtrace"
      paths={paths}
      color="#4C8DFF"
      dotColor="#9CC0FF"
      width={1.1}
      opacity={0.45}
      dash={[2, 2]}
      dotRadius={2}
      periodMs={6000}
    />
  );
}
