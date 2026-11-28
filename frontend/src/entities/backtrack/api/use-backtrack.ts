import { useQuery } from "@tanstack/react-query";
import { apiClient, unwrapAs, type BacktrackResponse, type Find } from "@/shared/api";

/** Likely launch areas for a found cargo (winds run backwards). */
export function useBacktrack(find: Find | null | undefined, nParticles = 1000) {
  return useQuery({
    queryKey: ["backtrack", find?.lat, find?.lon, find?.time, nParticles],
    queryFn: () =>
      unwrapAs<BacktrackResponse>(apiClient.POST("/api/v1/backtrack", { body: { find: find as Find, n_particles: nParticles } })),
    enabled: !!find,
    staleTime: Infinity,
  });
}
