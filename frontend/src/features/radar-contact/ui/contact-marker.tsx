import { Marker } from "react-map-gl/maplibre";
import { CircleZone, RadarSymbol } from "@/shared/ui";

/** Radar contact with its 1σ error circle. */
export function ContactMarker({ lat, lon, sigmaKm }: { lat: number; lon: number; sigmaKm: number }) {
  return (
    <>
      <CircleZone
        id="radar-contact-sigma"
        lon={lon}
        lat={lat}
        radiusKm={sigmaKm}
        color="#E6E8EB"
        lineOpacity={0.55}
        lineWidth={1.2}
        dash={[2.5, 3.3]}
      />
      <Marker longitude={lon} latitude={lat} anchor="center">
        <RadarSymbol />
      </Marker>
    </>
  );
}
