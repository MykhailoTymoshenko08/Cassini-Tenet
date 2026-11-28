import { create } from "zustand";
import type { StagingMode } from "@/shared/api";

type PlanOptions = {
  /** "stations": crews start at their bases; "forecast": at positions staged for the night's forecast. */
  staging: StagingMode;
  setStaging: (staging: StagingMode) => void;
};

export const usePlanOptions = create<PlanOptions>()((set) => ({
  staging: "forecast",
  setStaging: (staging) => set({ staging }),
}));
