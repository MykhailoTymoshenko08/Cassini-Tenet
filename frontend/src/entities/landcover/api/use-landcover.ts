import { useQuery } from "@tanstack/react-query";
import { apiClient, unwrapAs, type LandcoverLayer } from "@/shared/api";

export function useLandcover() {
  return useQuery({
    queryKey: ["layers", "landcover"],
    queryFn: () => unwrapAs<LandcoverLayer>(apiClient.GET("/api/v1/layers/landcover")),
    staleTime: Infinity,
  });
}
