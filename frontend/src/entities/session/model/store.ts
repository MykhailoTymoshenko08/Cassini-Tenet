import { create } from "zustand";
import type { AssimilationResponse, Find, PlanResponse } from "@/shared/api";

/** A find chosen for back-tracking, with how it should be described. */
export type BacktrackTarget = {
  find: Find;
  label: string;
  /** True for a Galileo / geocoded position, false for an approximate one. */
  exact: boolean;
  synthetic: boolean;
  /** True when the dataset gave no usable time and one was assumed. */
  timeAssumed?: boolean;
  /** Event id when the find comes from the /finds dataset. */
  eventId?: string;
};

type SessionState = {
  /** Evening date of the selected night, "2025-10-04". */
  night: string | null;
  /** Result of the last radar contact for the selected night. */
  assimilation: AssimilationResponse | null;
  plan: PlanResponse | null;
  backtrack: BacktrackTarget | null;
  setNight: (night: string) => void;
  setIntercept: (assimilation: AssimilationResponse, plan: PlanResponse | null) => void;
  clearIntercept: () => void;
  setBacktrack: (target: BacktrackTarget | null) => void;
};

export const useSession = create<SessionState>()((set, get) => ({
  night: null,
  assimilation: null,
  plan: null,
  backtrack: null,
  setNight: (night) => {
    if (get().night === night) return;
    set({ night, assimilation: null, plan: null, backtrack: null });
  },
  setIntercept: (assimilation, plan) => set({ assimilation, plan }),
  clearIntercept: () => set({ assimilation: null, plan: null }),
  setBacktrack: (backtrack) => set({ backtrack }),
}));
