import type { FindFeature, FindProps } from "@/shared/api";

export function findPlace(f: FindFeature): string {
  const { place, municipality, municipalities, event_id } = f.properties;
  const area = municipalities.length > 0 ? municipalities.join(", ") : municipality;
  if (place && area) return `${place}, ${area}`;
  return place ?? area ?? event_id;
}

export type PositionKind = "exact" | "approximate" | "none";

/** geometry null → no position; geocoded false → a mock position near the municipality. */
export function positionKind(f: FindFeature): PositionKind {
  if (!f.geometry) return "none";
  return f.properties.geocoded ? "exact" : "approximate";
}

const PRECISION: Record<FindProps["precision"], string> = {
  point: "exact spot",
  village: "village",
  district: "district",
  "district-set": "several districts",
  none: "not stated",
};

/** "village", "district · approx.", "no position". */
export function positionLabel(f: FindFeature): string {
  const kind = positionKind(f);
  if (kind === "none") return "no position";
  const precision = PRECISION[f.properties.precision];
  return kind === "approximate" ? `${precision} · approx.` : precision;
}

const TYPE: Record<FindProps["type"], string | null> = {
  balloon: null,
  drone: "drone",
  cache: "stash",
  pickup: "collector caught",
  unknown: "type unknown",
};

/** A short tag for anything that is not a plain balloon landing, else null. */
export function findTypeLabel(f: FindFeature): string | null {
  return TYPE[f.properties.type];
}

/**
 * Best find to trace back by default: a balloon in the area of interest with a real
 * position, then any balloon in the area, then anything located.
 */
export function bestFindToTrace(finds: FindFeature[]): FindFeature | undefined {
  const located = finds.filter((f) => f.geometry);
  const balloonsInArea = located.filter((f) => f.properties.type === "balloon" && f.properties.in_aoi);
  return (
    balloonsInArea.find((f) => f.properties.geocoded && f.properties.precision === "point") ??
    balloonsInArea.find((f) => f.properties.geocoded) ??
    balloonsInArea[0] ??
    located[0]
  );
}
