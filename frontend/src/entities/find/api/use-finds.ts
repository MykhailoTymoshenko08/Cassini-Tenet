import { useQuery } from "@tanstack/react-query";
import { apiClient, unwrapAs, type FindsResponse, type ValidationResponse } from "@/shared/api";

/** Historical finds of one night (positions may be mock geocoding). */
export function useFinds(night: string | null) {
  return useQuery({
    queryKey: ["finds", night],
    queryFn: () => unwrapAs<FindsResponse>(apiClient.GET("/api/v1/finds", { params: { query: { night } } })),
    enabled: night !== null,
    staleTime: 5 * 60_000,
  });
}

/** Hit rate of a simulation against that night's finds. */
export function useValidation(simulationId: string | undefined) {
  return useQuery({
    queryKey: ["validate", simulationId],
    queryFn: () => unwrapAs<ValidationResponse>(apiClient.POST("/api/v1/validate", { body: { simulation_id: simulationId ?? "" } })),
    enabled: !!simulationId,
    staleTime: Infinity,
  });
}
