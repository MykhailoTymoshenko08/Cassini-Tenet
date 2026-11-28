import { useQuery } from "@tanstack/react-query";
import { apiClient, unwrapAs, type Scenarios } from "@/shared/api";

export function useScenarios() {
  return useQuery({
    queryKey: ["scenarios"],
    queryFn: () => unwrapAs<Scenarios>(apiClient.GET("/api/v1/scenarios")),
    staleTime: Infinity,
  });
}
