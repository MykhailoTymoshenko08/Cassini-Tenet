import { Marker } from "react-map-gl/maplibre";
import type { Airport, NamedPlace, ScenarioCrew } from "@/shared/api";
import { AirportSymbol, CircleZone, CollectorSymbol, CrewSymbol } from "@/shared/ui";

/** Crews at their positions; `labels` overrides the name, e.g. "Vilnius district crew · 13 min". */
export function CrewMarkers({
  crews,
  labels,
  leadId,
}: {
  crews: ScenarioCrew[];
  labels?: Record<string, string>;
  leadId?: string | null;
}) {
  return (
    <>
      {crews.map((c) => (
        <Marker key={c.id} longitude={c.lon} latitude={c.lat} anchor="center">
          <CrewSymbol label={labels?.[c.id] ?? c.name} lead={c.id === leadId} />
        </Marker>
      ))}
    </>
  );
}

/** Where collector vehicles are expected to come from. */
export function CollectorMarkers({ origins, label }: { origins: NamedPlace[]; label?: (o: NamedPlace) => string }) {
  return (
    <>
      {origins.map((o) => (
        <Marker key={`${o.name}-${o.lat}-${o.lon}`} longitude={o.lon} latitude={o.lat} anchor="center">
          <CollectorSymbol label={label ? label(o) : `Collector · ${o.name}`} />
        </Marker>
      ))}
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
