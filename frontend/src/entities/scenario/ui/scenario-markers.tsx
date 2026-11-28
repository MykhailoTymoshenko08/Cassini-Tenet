import { Fragment } from "react";
import { Marker } from "react-map-gl/maplibre";
import type { Airport, ScenarioCrew } from "@/shared/api";
import { AirportSymbol, CircleZone, CrewSymbol } from "@/shared/ui";

/**
 * Crews at their positions; `labels` overrides the name, e.g. "Vilnius district crew · 13 min".
 * `positions` moves crews to staged positions ([lon, lat] by crew id); their bases stay as faint outlines.
 */
export function CrewMarkers({
  crews,
  labels,
  leadId,
  positions,
}: {
  crews: ScenarioCrew[];
  labels?: Record<string, string>;
  leadId?: string | null;
  positions?: Record<string, [number, number]>;
}) {
  return (
    <>
      {crews.map((c) => {
        const moved = positions?.[c.id];
        return (
          <Fragment key={c.id}>
            {moved && (
              <Marker longitude={c.lon} latitude={c.lat} anchor="center">
                <CrewSymbol label={c.name} agency={c.agency} ghost />
              </Marker>
            )}
            <Marker longitude={moved?.[0] ?? c.lon} latitude={moved?.[1] ?? c.lat} anchor="center">
              <CrewSymbol label={labels?.[c.id] ?? c.name} lead={c.id === leadId} agency={c.agency} />
            </Marker>
          </Fragment>
        );
      })}
    </>
  );
}

/** The airport buffer, with the share of simulated tracks that cross it. */
export function AirportZone({ airport, probability }: { airport: Airport; probability?: number }) {
  const share = probability === undefined ? "" : ` · ${Math.round(probability * 100)}% of tracks`;
  return (
    <>
      <CircleZone
        id="airport-zone"
        lon={airport.lon}
        lat={airport.lat}
        radiusKm={airport.buffer_km}
        color="#C8102E"
        fillOpacity={0.06}
        lineWidth={1.6}
        dash={[3, 3]}
      />
      <Marker longitude={airport.lon} latitude={airport.lat} anchor="center">
        <AirportSymbol label={`${airport.name} airport${share}`} />
      </Marker>
    </>
  );
}
