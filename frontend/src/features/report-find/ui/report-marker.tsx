import { Marker } from "react-map-gl/maplibre";
import { CircleZone, FindSymbol } from "@/shared/ui";
import { useReportDraft } from "../model/draft";

/** The position being reported, with its GNSS accuracy circle when it is wider than the marker. */
export function ReportMarker() {
  const { open, lat, lon, accuracyM, source } = useReportDraft();
  if (!open || lat === null || lon === null) return null;
  const showAccuracy = source === "gnss" && accuracyM !== null && accuracyM > 25;
  return (
    <>
      {showAccuracy && (
        <CircleZone
          id="report-accuracy"
          lon={lon}
          lat={lat}
          radiusKm={accuracyM / 1000}
          color="#9CC0FF"
          fillOpacity={0.12}
          lineOpacity={0.7}
          lineWidth={1.2}
        />
      )}
      <Marker longitude={lon} latitude={lat} anchor="center">
        <FindSymbol exact selected label="New find" />
      </Marker>
    </>
  );
}
