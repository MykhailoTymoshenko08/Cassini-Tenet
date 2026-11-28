import { ApiError } from "./client";

/** What the person can do about an error. */
export type ErrorAction = "retry" | "reload" | "none";

export type FriendlyError = {
  /** One or two plain sentences: what happened and what to do. No codes, no jargon. */
  message: string;
  action: ErrorAction;
  /** For the "Technical details" disclosure and bug reports. */
  technical: string;
};

/** Field paths from a 422 validation error, in words people use. */
const FIELD_NAMES: Record<string, string> = {
  lat: "latitude",
  lon: "longitude",
  time: "time",
  altitude_m: "altitude",
  sigma_km: "position error",
  night: "night",
  n_particles: "number of balloons",
  crews: "crews",
  simulation_id: "forecast",
};

function fieldList(details: unknown): { text: string; plural: boolean } | null {
  if (!Array.isArray(details)) return null;
  const names = new Set<string>();
  for (const d of details) {
    const loc = (d as { loc?: unknown }).loc;
    if (!Array.isArray(loc)) continue;
    const last = [...loc].reverse().find((p) => typeof p === "string" && p !== "body");
    if (typeof last === "string") names.add(FIELD_NAMES[last] ?? last.replace(/_/g, " "));
  }
  if (names.size === 0) return null;
  const list = [...names];
  const text = list.length === 1 ? list[0]! : `${list.slice(0, -1).join(", ")} and ${list[list.length - 1]}`;
  return { text, plural: list.length > 1 };
}

function localTime(iso: unknown): string | null {
  if (typeof iso !== "string") return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "Europe/Vilnius",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  }).format(d);
}

function technicalLine(e: ApiError): string {
  const parts = [e.status ? `HTTP ${e.status}` : "no response", e.code];
  if (e.requestId) parts.push(`request ${e.requestId}`);
  return `${parts.join(" · ")}\n${e.message}`;
}

function describeApi(e: ApiError): Omit<FriendlyError, "technical"> {
  const details = (e.details ?? {}) as Record<string, unknown>;
  switch (e.code) {
    case "offline":
      return { message: "You’re offline. Check your internet connection, then try again.", action: "retry" };
    case "network_error":
      return {
        message: "We can’t reach the TENET server. It may be restarting — try again in a moment.",
        action: "retry",
      };
    case "simulation_not_found":
      return {
        message: "This forecast has expired on the server, so we’re running it again. Try once more in a few seconds.",
        action: "retry",
      };
    case "night_not_available":
      return { message: "There’s no wind data for this night yet. Pick another night at the top of the page.", action: "none" };
    case "outside_aoi": {
      const aoi = details.aoi as { lat_min?: number; lat_max?: number; lon_min?: number; lon_max?: number } | undefined;
      const area =
        aoi && aoi.lat_min !== undefined
          ? ` (${aoi.lat_min}–${aoi.lat_max}° N, ${aoi.lon_min}–${aoi.lon_max}° E)`
          : "";
      return {
        message: `That point is outside the area TENET covers${area}. Move it closer to the border region.`,
        action: "none",
      };
    }
    case "outside_lithuania":
      return {
        message: "That point isn’t in Lithuania. Finds and crews can only be placed inside Lithuania.",
        action: "none",
      };
    case "find_time_in_future":
      return { message: "That time is still in the future. Enter when the cargo was actually found.", action: "none" };
    case "find_time_too_old":
      return {
        message: "A report from the phone’s location must be from the last 14 days. For an older find, place it on the map instead.",
        action: "none",
      };
    case "client_request_id_conflict":
      return {
        message: "This report was already sent with different details. Change something and send it again as a new report.",
        action: "none",
      };
    case "find_not_found":
      return { message: "We couldn’t find that report. It may have been removed by a demo reset.", action: "reload" };
    case "route_unreachable":
    case "route_outside_lithuania":
    case "checkpoints_unavailable":
      return {
        message: "No safe route or roadblock could be found for this zone, so there’s no plan. Try another radar contact.",
        action: "none",
      };
    case "staging_unavailable":
      return {
        message:
          "Staging crews needs the real road network, and it isn’t ready on the server (it runs demo routing or is still loading). Crews stay at their bases.",
        action: "retry",
      };
    case "outside_night": {
      const from = localTime(details.from);
      const to = localTime(details.to);
      const range = from && to ? ` Use a time between ${from} and ${to}.` : " Use a time between noon and noon the next day.";
      return { message: `That time isn’t part of the selected night.${range}`, action: "none" };
    }
    case "not_a_forward_simulation":
      return {
        message: "This forecast already includes a radar contact. Switch to “Forecast only” and enter the contact again.",
        action: "none",
      };
    case "duplicate_crew_id":
      return { message: "Two crews have the same ID, so orders can’t be assigned. The crew list needs fixing.", action: "none" };
    case "unknown_level":
    case "no_collector_origins":
      return {
        message: "Planning isn’t set up for this forecast yet. The zone is ready; routes and checkpoints aren’t.",
        action: "none",
      };
    case "finds_dataset_invalid":
      return { message: "The list of past finds couldn’t be read. The team needs to fix the data file.", action: "none" };
    case "backend_not_available":
    case "not_implemented":
      return { message: "This part isn’t switched on yet on the server. Everything else still works.", action: "none" };
    case "validation_error":
    case "bad_request": {
      const fields = fieldList(e.details);
      return {
        message: fields
          ? `The ${fields.text} ${fields.plural ? "weren’t" : "wasn’t"} accepted. Check ${fields.plural ? "them" : "it"} and try again.`
          : "Some of the values weren’t accepted. Check them and try again.",
        action: "none",
      };
    }
    case "not_found":
      return { message: "We couldn’t find what you asked for. It may have expired — reload the page.", action: "reload" };
  }
  if (e.status === 502 || e.status === 503 || e.status === 504) {
    return { message: "The server isn’t responding right now. Try again in a moment.", action: "retry" };
  }
  if (e.status >= 500) {
    return {
      message: "Something went wrong on our side. Try again; if it keeps happening, send the technical details to the team.",
      action: "retry",
    };
  }
  return { message: "Something went wrong. Try again.", action: "retry" };
}

/** Turns any thrown value into something a person can read and act on. */
export function describeError(error: unknown): FriendlyError {
  if (error instanceof ApiError) return { ...describeApi(error), technical: technicalLine(error) };
  const technical = error instanceof Error ? `${error.name}: ${error.message}` : String(error);
  return { message: "Something went wrong. Try again.", action: "retry", technical };
}
