import "maplibre-gl/dist/maplibre-gl.css";
import "../config/worker";
import { useEffect, useRef, useState, type ReactNode } from "react";
import Map, { NavigationControl, ScaleControl, type MapLayerMouseEvent, type MapRef } from "react-map-gl/maplibre";
import { env } from "@/shared/config";
import type { BBox } from "@/shared/lib/geo";
import { INITIAL_VIEW, MAX_BOUNDS, MIN_ZOOM } from "../config/map";
import styles from "./map-view.module.css";

type MapViewProps = {
  children?: ReactNode;
  /** Fit the camera to these bounds whenever they change: [west, south, east, north]. */
  fitTo?: BBox | null;
  /** Extra attribution for the data drawn on top, e.g. "C3S ERA5". */
  attribution?: string;
  onClick?: (lngLat: { lng: number; lat: number }) => void;
  cursor?: string;
};

export function MapView({ children, fitTo, attribution, onClick, cursor }: MapViewProps) {
  const mapRef = useRef<MapRef>(null);
  /** The background map (streets, places) failed; our layers still draw on a plain background. */
  const [baseMapFailed, setBaseMapFailed] = useState(false);
  const fitKey = fitTo ? fitTo.map((v) => v.toFixed(4)).join(",") : "";

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !fitTo) return;
    map.fitBounds(
      [
        [fitTo[0], fitTo[1]],
        [fitTo[2], fitTo[3]],
      ],
      { padding: 48, duration: 600, maxZoom: 12.5 },
    );
    // fitKey stands for fitTo's value; a new array with the same numbers must not refit.
  }, [fitKey]);

  return (
    <div className={styles.root}>
      <Map
        ref={mapRef}
        initialViewState={INITIAL_VIEW}
        maxBounds={MAX_BOUNDS}
        minZoom={MIN_ZOOM}
        mapStyle={env.mapStyleUrl}
        attributionControl={{ compact: true, customAttribution: attribution }}
        cursor={cursor}
        onError={(e) => {
          console.warn("Map error", e.error);
          // Only a failed style means no background; a single missing tile is not worth a notice.
          if (!e.target.isStyleLoaded()) setBaseMapFailed(true);
        }}
        onClick={onClick ? (e: MapLayerMouseEvent) => onClick(e.lngLat) : undefined}
        onLoad={() => {
          setBaseMapFailed(false);
          if (fitTo) {
            mapRef.current?.fitBounds(
              [
                [fitTo[0], fitTo[1]],
                [fitTo[2], fitTo[3]],
              ],
              { padding: 48, duration: 0, maxZoom: 12.5 },
            );
          }
        }}
      >
        <NavigationControl position="top-right" showCompass={false} />
        <ScaleControl position="bottom-right" unit="metric" />
        {children}
      </Map>
      {baseMapFailed && (
        <p role="status" className={styles.notice}>
          The background map didn’t load, so streets and place names are missing. Zones, routes and markers are still
          shown.
        </p>
      )}
    </div>
  );
}
