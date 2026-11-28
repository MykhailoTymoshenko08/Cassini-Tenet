import type { AreaGeometry } from "@/shared/api";

type Position = [number, number];
export type BBox = [number, number, number, number];

const EARTH_KM_PER_DEG_LAT = 110.574;

function kmPerDegLon(lat: number): number {
  return 111.32 * Math.cos((lat * Math.PI) / 180);
}

/** Approximate circle (fine at a few tens of km) as a GeoJSON Polygon. */
export function circlePolygon(lon: number, lat: number, radiusKm: number, steps = 64) {
  const ring: Position[] = [];
  for (let i = 0; i <= steps; i += 1) {
    const a = (i / steps) * 2 * Math.PI;
    ring.push([
      lon + (radiusKm * Math.cos(a)) / kmPerDegLon(lat),
      lat + (radiusKm * Math.sin(a)) / EARTH_KM_PER_DEG_LAT,
    ]);
  }
  return { type: "Polygon" as const, coordinates: [ring] };
}

/** Axis-aligned square of `sizeKm` centred on a point. */
export function squarePolygon(lon: number, lat: number, sizeKm: number) {
  const dx = sizeKm / 2 / kmPerDegLon(lat);
  const dy = sizeKm / 2 / EARTH_KM_PER_DEG_LAT;
  const ring: Position[] = [
    [lon - dx, lat - dy],
    [lon + dx, lat - dy],
    [lon + dx, lat + dy],
    [lon - dx, lat + dy],
    [lon - dx, lat - dy],
  ];
  return { type: "Polygon" as const, coordinates: [ring] };
}

function extend(box: BBox | null, [lon, lat]: Position): BBox {
  if (!box) return [lon, lat, lon, lat];
  return [Math.min(box[0], lon), Math.min(box[1], lat), Math.max(box[2], lon), Math.max(box[3], lat)];
}

export function bboxOfArea(geometry: AreaGeometry): BBox | null {
  let box: BBox | null = null;
  const polygons = geometry.type === "Polygon" ? [geometry.coordinates] : geometry.coordinates;
  for (const polygon of polygons) {
    for (const ring of polygon) {
      for (const p of ring) box = extend(box, p);
    }
  }
  return box;
}

export function bboxOfPoints(points: Position[]): BBox | null {
  let box: BBox | null = null;
  for (const p of points) box = extend(box, p);
  return box;
}

export function unionBBox(...boxes: (BBox | null | undefined)[]): BBox | null {
  let out: BBox | null = null;
  for (const b of boxes) {
    if (!b) continue;
    out = extend(extend(out, [b[0], b[1]]), [b[2], b[3]]);
  }
  return out;
}

/** Point with the highest weight, e.g. the densest heatmap cell. */
export function argmax<T>(items: T[], score: (item: T) => number): T | undefined {
  let best: T | undefined;
  let bestScore = -Infinity;
  for (const item of items) {
    const s = score(item);
    if (s > bestScore) {
      best = item;
      bestScore = s;
    }
  }
  return best;
}
