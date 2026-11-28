import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useSession } from "@/entities/session";
import {
  ApiError,
  apiClient,
  unwrapAs,
  type AssimilationResponse,
  type Observation,
  type PlanRequest,
  type PlanResponse,
  type ScenarioCrew,
} from "@/shared/api";

type Input = {
  /** Previous result in the chain (a forecast for the first contact, then the last assimilation). */
  simulationId: string;
  /** Forecast simulation the chain started from. */
  chainRoot: string;
  /** Contacts in the chain after this one. */
  nContacts: number;
  observation: Observation;
  crews: ScenarioCrew[];
  nCheckpoints: number;
  targetLevel: number;
};

function asTargetLevel(level: number): PlanRequest["target_level"] {
  return level === 0.5 || level === 0.95 ? level : 0.8;
}

/** Lets other components know a radar contact is being processed (useIsMutating). */
export const NARROW_AND_PLAN = ["narrow-and-plan"] as const;

/** Radar contact → particle filter (/assimilate) → crew routes and checkpoints (/plan). */
export function useNarrowAndPlan() {
  const queryClient = useQueryClient();
  const setIntercept = useSession((s) => s.setIntercept);

  return useMutation({
    mutationKey: NARROW_AND_PLAN,
    mutationFn: async ({ simulationId, chainRoot, nContacts, observation, crews, nCheckpoints, targetLevel }: Input) => {
      const assimilation = await unwrapAs<AssimilationResponse>(
        apiClient.POST("/api/v1/assimilate", { body: { simulation_id: simulationId, observation } }),
      );
      // Keep the narrowed zone even if planning fails.
      setIntercept(assimilation, null, chainRoot, nContacts);

      const plan = await unwrapAs<PlanResponse>(
        apiClient.POST("/api/v1/plan", {
          body: {
            simulation_id: assimilation.simulation_id,
            // the scenario crew as the api describes it (agency, base, staging radius included)
            crews: crews.map(({ id, lat, lon, synthetic, agency, base_name, base, stage_radius_km }) => ({
              id, lat, lon, synthetic, agency, base_name, base, stage_radius_km,
            })),
            n_checkpoints: nCheckpoints,
            target_level: asTargetLevel(targetLevel),
            staging: "forecast",
            compare_staging: false, // api default; sent because generated types mark defaults required
          },
        }),
      );
      setIntercept(assimilation, plan, chainRoot, nContacts);
      return { assimilation, plan };
    },
    onError: (error) => {
      // The server forgot the simulation (restart or expiry): get a fresh one.
      if (error instanceof ApiError && error.code === "simulation_not_found") {
        void queryClient.invalidateQueries({ queryKey: ["simulate"] });
      }
    },
  });
}
