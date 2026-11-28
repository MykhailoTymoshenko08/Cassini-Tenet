import type { PlanResponse, RouteProps } from "@/shared/api";

/** Target sector edge length; the contract defines the target as a 1 km sector. */
export const TARGET_SECTOR_KM = 1;

/** Assigned (to_cargo) crew first, then checkpoints by rank. */
export function sortedRoutes(plan: PlanResponse): RouteProps[] {
  return plan.routes.features
    .map((f) => f.properties)
    .sort((a, b) => {
      if (a.role !== b.role) return a.role === "to_cargo" ? -1 : 1;
      return (a.checkpoint_rank ?? 0) - (b.checkpoint_rank ?? 0);
    });
}

export function assignedRoute(plan: PlanResponse): RouteProps | undefined {
  return plan.routes.features.find((f) => f.properties.is_assigned)?.properties;
}

/** "crew first by 12 min" / "collector first by 2 min". */
export function marginNote(marginMin: number): string {
  const m = Math.abs(Math.round(marginMin));
  if (m === 0) return "crew and collector arrive together";
  return marginMin > 0 ? `crew first by ${m} min` : `collector first by ${m} min`;
}

/** Checkpoint a to_checkpoint route drives to. */
export function checkpointOf(plan: PlanResponse, route: RouteProps) {
  if (route.role !== "to_checkpoint") return undefined;
  return plan.checkpoints.features.find((c) => c.properties.rank === route.checkpoint_rank);
}

const pct = (share: number) => `${Math.round(share * 100)}%`;

/**
 * The leak test in words, as the contract asks: lead with the fast detours and the time
 * the others lose, the strict share as small print. Null when the backend has no road graph (mock).
 */
export function leakSummary(kpi: PlanResponse["kpi"]): { lead: string; small: string | null } | null {
  const fast = kpi.leak_share_fast;
  if (fast == null) return null;
  let lead =
    fast === 0
      ? "No collector can get around the checkpoints without losing time."
      : `${pct(fast)} of collectors can get around the checkpoints without losing time.`;
  if (kpi.median_detour_added_min != null && fast < 1) {
    lead += ` The others lose about ${Math.round(kpi.median_detour_added_min)} min.`;
  }
  const strict = kpi.checkpoints_leak_share;
  return { lead, small: strict == null ? null : `Any detour, however long: ${pct(strict)}.` };
}

export function accessText(access: PlanResponse["target"]["properties"]["access_type"]): string {
  if (access === "road") return "next to a road";
  if (access === "track") return "next to a forest track";
  return "off-road, reached on foot";
}
