import { create } from "zustand";
import type { Observation, SimulationResponse } from "@/shared/api";
import { formatClock } from "@/shared/lib/format";
import { argmax } from "@/shared/lib/geo";

export type ContactDraft = {
  lat: string;
  lon: string;
  /** Local "HH:MM". */
  time: string;
  altitude: string;
  sigmaKm: number;
  /** Simulation the draft was prefilled from; a new one refills it. */
  prefilledFor: string | null;
};

type DraftState = ContactDraft & {
  set: (patch: Partial<ContactDraft>) => void;
  setPosition: (lat: number, lon: number) => void;
  /** Fill in the night's demo contact when the API has one, otherwise a guess from the forecast. */
  prefill: (simulation: SimulationResponse, sigmaKm: number, demo?: Observation | null) => void;
};

/** Median of the particles' landing times, minus 20 minutes: a plausible in-flight contact. */
function suggestedTime(simulation: SimulationResponse): string {
  const times = simulation.particles.features
    .map((f) => (f.properties.landed_at ? Date.parse(f.properties.landed_at) : NaN))
    .filter((t) => !Number.isNaN(t))
    .sort((a, b) => a - b);
  const median = times[Math.floor(times.length / 2)];
  if (median === undefined) return "23:00";
  return formatClock(new Date(median - 20 * 60_000));
}

export const useContactDraft = create<DraftState>()((set) => ({
  lat: "",
  lon: "",
  time: "",
  altitude: "",
  sigmaKm: 1.5,
  prefilledFor: null,
  set: (patch) => set(patch),
  setPosition: (lat, lon) => set({ lat: lat.toFixed(4), lon: lon.toFixed(4) }),
  prefill: (simulation, sigmaKm, demo) => {
    if (demo) {
      set({
        lat: demo.lat.toFixed(4),
        lon: demo.lon.toFixed(4),
        time: formatClock(new Date(demo.time)),
        altitude: demo.altitude_m == null ? "" : String(Math.round(demo.altitude_m)),
        sigmaKm: demo.sigma_km,
        prefilledFor: simulation.simulation_id,
      });
      return;
    }
    const densest = argmax(simulation.heatmap.features, (f) => f.properties.intensity);
    const [lon, lat] = densest?.geometry.coordinates ?? [25.1, 54.42];
    set({
      lat: lat.toFixed(4),
      lon: lon.toFixed(4),
      time: suggestedTime(simulation),
      altitude: "",
      sigmaKm,
      prefilledFor: simulation.simulation_id,
    });
  },
}));

/** Parsed draft position, or null while the inputs aren't numbers. */
export function draftPosition(d: Pick<ContactDraft, "lat" | "lon">): { lat: number; lon: number } | null {
  const lat = Number(d.lat);
  const lon = Number(d.lon);
  if (d.lat.trim() === "" || d.lon.trim() === "" || Number.isNaN(lat) || Number.isNaN(lon)) return null;
  return { lat, lon };
}
