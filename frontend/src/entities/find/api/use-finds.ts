import { useQuery } from "@tanstack/react-query";
import {
  apiClient,
  unwrapAs,
  type FindDetailResponse,
  type FindsResponse,
  type LaunchStatsResponse,
  type ValidationResponse,
} from "@/shared/api";

/** Query keys shared with features that write finds (Report find seeds and invalidates them). */
export const findKeys = {
  all: ["finds"] as const,
  night: (night: string | null) => ["finds", night] as const,
  detail: (eventId: string) => ["find", eventId] as const,
  launchStats: ["launch-stats"] as const,
  validation: ["validate"] as const,
};

/** Historical finds and field reports of one night (positions of historical ones may be mock geocoding). */
export function useFinds(night: string | null) {
  return useQuery({
    queryKey: findKeys.night(night),
    queryFn: () =>
      unwrapAs<FindsResponse>(apiClient.GET("/api/v1/finds", { params: { query: { night, origin: "all" } } })),
    enabled: night !== null,
    staleTime: 5 * 60_000,
  });
}

/** One find with its stored back-track (field reports have one; historical rows don't). */
export function useFindDetail(eventId: string | undefined) {
  return useQuery({
    queryKey: findKeys.detail(eventId ?? ""),
    queryFn: () =>
      unwrapAs<FindDetailResponse>(
        apiClient.GET("/api/v1/finds/{event_id}", { params: { path: { event_id: eventId ?? "" } } }),
      ),
    enabled: !!eventId,
    staleTime: Infinity,
  });
}

/** Launch-area evidence combined over every field report with a back-track. */
export function useLaunchStats() {
  return useQuery({
    queryKey: findKeys.launchStats,
    queryFn: () => unwrapAs<LaunchStatsResponse>(apiClient.GET("/api/v1/launch-stats")),
    staleTime: 60_000,
  });
}

/** Hit rate of a simulation against that night's finds. */
export function useValidation(simulationId: string | undefined) {
  return useQuery({
    queryKey: [...findKeys.validation, simulationId],
    queryFn: () =>
      unwrapAs<ValidationResponse>(apiClient.POST("/api/v1/validate", { body: { simulation_id: simulationId ?? "" } })),
    enabled: !!simulationId,
    staleTime: Infinity,
  });
}
