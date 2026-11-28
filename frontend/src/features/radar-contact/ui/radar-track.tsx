import { useMemo } from "react";
import { Marker } from "react-map-gl/maplibre";
import type { Observation } from "@/shared/api";
import { AnimatedPaths, RadarSymbol, type MovingPath } from "@/shared/ui";

/**
 * "Radar lock": the balloon's track through the radar contacts, in the order they were applied,
 * with a balloon moving along it. From the last contact a dashed line runs to where it is
 * expected to come down (the plan's target sector), the part the radar didn't see.
 * Earlier contacts get the radar symbol; the latest one is drawn by ContactMarker.
 */
export function RadarTrack({ track, landing }: { track: Observation[]; landing?: [number, number] | null }) {
  const seen = useMemo<MovingPath[]>(
    () => (track.length > 1 ? [{ coordinates: track.map((o) => [o.lon, o.lat] as [number, number]), phase: 0 }] : []),
    [track],
  );
  const last = track[track.length - 1];
  const descent = useMemo<MovingPath[]>(
    () => (last && landing ? [{ coordinates: [[last.lon, last.lat], landing], phase: 0 }] : []),
    [last, landing],
  );

  if (track.length === 0) return null;

  return (
    <>
      <AnimatedPaths
        id="radar-descent"
        paths={descent}
        color="#C8102E"
        width={1.6}
        opacity={0.7}
        dash={[2, 2]}
        dots={track.length <= 1}
        dotRadius={2.6}
        periodMs={3500}
      />
      <AnimatedPaths
        id="radar-track"
        paths={seen}
        color="#C8102E"
        width={2.4}
        opacity={0.9}
        dotRadius={3}
        periodMs={4500}
      />
      {track.slice(0, -1).map((o, i) => (
        <Marker key={`${o.time}-${i}`} longitude={o.lon} latitude={o.lat} anchor="center">
          <RadarSymbol label={`Radar contact ${i + 1}`} />
        </Marker>
      ))}
    </>
  );
}
