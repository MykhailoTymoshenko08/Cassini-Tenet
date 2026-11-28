import { useQuery } from "@tanstack/react-query";
import { create } from "zustand";
import { toApiCrews } from "@/entities/scenario";
import { apiClient, unwrapAs, type ScenarioCrew, type StageResponse } from "@/shared/api";

/** Reach window the server uses by default (routing.staging_reach_min); /plan reuses a matching /stage. */
export const DEFAULT_REACH_MIN = 20;

type StagingState = {
  /** Simulations the operator asked to stage crews for (the request is heavy, so it is opt-in). */
  requested: Record<string, true>;
  /** Show staged positions on the map, or crews at their bases. */
  showStaged: boolean;
  request: (simulationId: string) => void;
  setShowStaged: (show: boolean) => void;
};

export const useStagingStore = create<StagingState>()((set) => ({
  requested: {},
  showStaged: true,
  request: (simulationId) => set((s) => ({ requested: { ...s.requested, [simulationId]: true }, showStaged: true })),
  setShowStaged: (showStaged) => set({ showStaged }),
}));

/**
 * POST /stage: before radar contact, where each crew should wait so the most likely landings
 * are within `reach_min` road minutes of a crew. The server caches it per simulation and crew set.
 */
export function useStaging(simulationId: string | undefined, crews: ScenarioCrew[] | undefined) {
  const requested = useStagingStore((s) => (simulationId ? !!s.requested[simulationId] : false));
  return useQuery({
    queryKey: ["stage", simulationId, crews?.map((c) => c.id).join(","), DEFAULT_REACH_MIN],
    queryFn: () =>
      unwrapAs<StageResponse>(
        apiClient.POST("/api/v1/stage", {
          body: { simulation_id: simulationId ?? "", crews: toApiCrews(crews ?? []), reach_min: DEFAULT_REACH_MIN },
        }),
      ),
    enabled: requested && !!simulationId && !!crews && crews.length > 0,
    staleTime: Infinity,
  });
}

/** Staged positions by crew id ([lon, lat]) when they are shown, else undefined (crews at their bases). */
export function useStagedPositions(
  simulationId: string | undefined,
  crews: ScenarioCrew[] | undefined,
): Record<string, [number, number]> | undefined {
  const staging = useStaging(simulationId, crews);
  const show = useStagingStore((s) => s.showStaged);
  if (!show || !staging.data) return undefined;
  return Object.fromEntries(staging.data.staging_positions.map((p) => [p.crew_id, [p.lon, p.lat] as [number, number]]));
}
