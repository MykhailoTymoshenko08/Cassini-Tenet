import { useQuery } from "@tanstack/react-query";
import { apiClient, unwrapAs, type SimulationResponse } from "@/shared/api";

export function simulationKey(night: string | null, nParticles: number) {
  return ["simulate", night, nParticles] as const;
}

/** Monte Carlo forecast for one night. Kept for the session: its id feeds /assimilate and /plan. */
export function useSimulation(night: string | null, nParticles = 2000) {
  return useQuery({
    queryKey: simulationKey(night, nParticles),
    queryFn: () =>
      unwrapAs<SimulationResponse>(apiClient.POST("/api/v1/simulate", { body: { night: night ?? "", n_particles: nParticles } })),
    enabled: night !== null,
    staleTime: Infinity,
  });
}
