import { Layer, Source } from "react-map-gl/maplibre";
import type { LandcoverLayer as LandcoverConfig } from "@/shared/api";
import { env } from "@/shared/config";

function tileUrl(config: LandcoverConfig): string | null {
  if (config.type === "xyz") {
    // The API may return its own host behind the dev proxy. Keep local tiles on the app origin.
    return env.apiBaseUrl
      ? config.url
      : config.url.replace(/^https?:\/\/[^/]+(?=\/api\/v1\/tiles\/landcover\/)/, "");
  }
  if (config.type === "wms") {
    const params = new URLSearchParams({
      SERVICE: "WMS",
      VERSION: "1.1.1",
      REQUEST: "GetMap",
      LAYERS: config.layers ?? "",
      STYLES: "",
      FORMAT: "image/png",
      TRANSPARENT: "true",
      SRS: "EPSG:3857",
      WIDTH: "256",
      HEIGHT: "256",
    });
    const sep = config.url.includes("?") ? "&" : "?";
    // The bbox placeholder must stay unescaped for MapLibre to fill it in.
    return `${config.url}${sep}${params.toString()}&BBOX={bbox-epsg-3857}`;
  }
  return null;
}

/** True when the layer can actually be drawn (not a placeholder URL, a raster type). */
export function isLandcoverRenderable(config: LandcoverConfig | undefined): boolean {
  return !!config && !config.placeholder && tileUrl(config) !== null;
}

/**
 * Copernicus land cover under the zones. Mount it before the zone layers;
 * it is hidden rather than unmounted so it stays underneath.
 */
export function LandcoverLayer({ config, visible = true }: { config: LandcoverConfig; visible?: boolean }) {
  const url = isLandcoverRenderable(config) ? tileUrl(config) : null;
  if (!url) return null;
  return (
    <Source id="landcover" type="raster" tiles={[url]} tileSize={256} attribution={config.attribution}>
      <Layer
        id="landcover-raster"
        type="raster"
        layout={{ visibility: visible ? "visible" : "none" }}
        paint={{ "raster-opacity": config.opacity }}
      />
    </Source>
  );
}
