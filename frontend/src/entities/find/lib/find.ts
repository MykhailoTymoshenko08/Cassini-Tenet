import type { FindFeature, FindProps } from "@/shared/api";

/**
 * Where a find was, for people: the village or spot when the report names one, then the
 * district. District-level reports list their districts ("Šalčininkai district and 4 more");
 * their `place` column holds dataset notes, not places, so it is left out.
 */
export function findPlace(f: FindFeature): string {
  const { place, municipality, municipalities, precision, event_id } = f.properties;
  const districts = municipalities.length > 0 ? municipalities : municipality ? [municipality] : [];
  const area =
    districts.length > 2 ? `${districts[0]} and ${districts.length - 1} more` : districts.join(", ") || null;
  const named = (precision === "point" || precision === "village") && place ? place : null;
  if (named && area) return `${named}, ${area}`;
  return named ?? area ?? event_id;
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

/** True for a report sent from the field (POST /finds), as opposed to a row of the historical dataset. */
export function isFieldReport(f: FindFeature): boolean {
  return f.properties.origin === "field_report";
}

/**
 * The position line the contract prescribes, verbatim: "Position: " + position_note, e.g.
 * "Position: GNSS (Galileo-enabled)". Never claim the fix was Galileo-verified.
 */
export function positionLine(note: string | null | undefined): string | null {
  return note ? `Position: ${note}` : null;
}

/** "village", "district · approx.", "GNSS ±7 m", "map click", "no position". */
export function positionLabel(f: FindFeature): string {
  if (isFieldReport(f)) {
    const acc = f.properties.accuracy_m;
    if (f.properties.position_source === "map_click") return "map click";
    return acc != null ? `GNSS ±${Math.round(acc)} m` : "GNSS";
  }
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

/** "Field report 00:22" for reports (they have no place name), else the place. */
export function findTitle(f: FindFeature): string {
  if (!isFieldReport(f)) return findPlace(f);
  const t = f.properties.time_local;
  return t ? `Field report ${t}` : `Field report ${f.properties.event_id}`;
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
