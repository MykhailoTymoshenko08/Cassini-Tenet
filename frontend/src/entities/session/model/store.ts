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
  /** Set for a field report (POST /finds): its stored back-track is read with GET /finds/{id}. */
  fieldReportId?: string;
  /** "GNSS (Galileo-enabled)" or "Map click (demo)", from the server. */
  positionNote?: string | null;
  accuracyM?: number | null;
  /** meta.warnings from the report, shown as they are. */
  warnings?: string[];
};

type SessionState = {
  /** Evening date of the selected night, "2025-10-04". */
  night: string | null;
  /** Result of the last radar contact for the selected night (contacts are chained). */
  assimilation: AssimilationResponse | null;
  plan: PlanResponse | null;
  /** Forecast simulation the contact chain started from, and how many contacts it has. */
  chainRoot: string | null;
  nContacts: number;
  backtrack: BacktrackTarget | null;
  setNight: (night: string) => void;
  setIntercept: (assimilation: AssimilationResponse, plan: PlanResponse | null, chainRoot: string, nContacts: number) => void;
  clearIntercept: () => void;
  setBacktrack: (target: BacktrackTarget | null) => void;
};

export const useSession = create<SessionState>()((set, get) => ({
  night: null,
  assimilation: null,
  plan: null,
  chainRoot: null,
  nContacts: 0,
  backtrack: null,
  setNight: (night) => {
    if (get().night === night) return;
    set({ night, assimilation: null, plan: null, chainRoot: null, nContacts: 0, backtrack: null });
  },
  setIntercept: (assimilation, plan, chainRoot, nContacts) => set({ assimilation, plan, chainRoot, nContacts }),
  clearIntercept: () => set({ assimilation: null, plan: null, chainRoot: null, nContacts: 0 }),
  setBacktrack: (backtrack) => set({ backtrack }),
}));
