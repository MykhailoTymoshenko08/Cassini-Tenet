import type { Crew, ScenarioCrew } from "@/shared/api";

/** /scenarios crews as /plan and /stage want them: agency, base and staging radius included. */
export function toApiCrews(crews: ScenarioCrew[]): Crew[] {
  return crews.map(({ id, lat, lon, synthetic, agency, base_name, base, stage_radius_km }) => ({
    id,
    lat,
    lon,
    synthetic,
    agency,
    base_name,
    base,
    stage_radius_km,
  }));
}

export function agencyLabel(agency: Crew["agency"] | undefined): string {
  return agency === "police" ? "Police" : "Border guard";
}
