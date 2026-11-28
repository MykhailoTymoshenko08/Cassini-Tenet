import { useQuery } from "@tanstack/react-query";
import { apiClient, unwrap } from "@/shared/api";

export function useHealth() {
  return useQuery({
    queryKey: ["health"],
    queryFn: () => unwrap(apiClient.GET("/api/v1/health")),
    refetchInterval: 30_000,
  });
}
