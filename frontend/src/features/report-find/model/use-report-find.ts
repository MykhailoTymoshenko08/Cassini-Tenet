import { useMutation, useQueryClient } from "@tanstack/react-query";
import { findKeys } from "@/entities/find";
import { apiClient, unwrapAs, type FieldFindRequest, type FieldFindResponse } from "@/shared/api";

/**
 * POST /finds: the server stores the find, back-tracks it and returns the launch zone.
 * The answer is put straight into the find-detail cache, so the map shows the launch
 * zone without another request; lists and statistics that include finds are refreshed.
 */
export function useReportFind() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (body: FieldFindRequest) =>
      unwrapAs<FieldFindResponse>(apiClient.POST("/api/v1/finds", { body })),
    onSuccess: (res) => {
      queryClient.setQueryData(findKeys.detail(res.find.properties.event_id), {
        meta: res.meta,
        find: res.find,
        backtrack: res.backtrack,
      });
      void queryClient.invalidateQueries({ queryKey: findKeys.all });
      void queryClient.invalidateQueries({ queryKey: findKeys.launchStats });
      void queryClient.invalidateQueries({ queryKey: findKeys.validation });
    },
  });
}
