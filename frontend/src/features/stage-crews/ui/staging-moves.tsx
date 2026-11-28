import { useMemo } from "react";
import type { ScenarioCrew } from "@/shared/api";
import { AnimatedPaths, type MovingPath } from "@/shared/ui";

/** Crews driving from their bases to the staged positions (straight lines: the move happens before the night). */
export function StagingMoves({
  crews,
  positions,
}: {
  crews: ScenarioCrew[];
  positions: Record<string, [number, number]> | undefined;
}) {
  const paths = useMemo<MovingPath[]>(() => {
    if (!positions) return [];
    return crews
      .filter((c) => positions[c.id])
      .map((c, i) => ({ coordinates: [[c.lon, c.lat], positions[c.id]!], phase: (i * 0.618) % 1 }));
  }, [crews, positions]);

  return (
    <AnimatedPaths
      id="staging-moves"
      paths={paths}
      color="#4C8DFF"
      dotColor="#9CC0FF"
      width={1.4}
      opacity={0.6}
      dash={[2, 2]}
      dotRadius={2.6}
      periodMs={4000}
    />
  );
}
