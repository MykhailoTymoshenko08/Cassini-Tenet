import { useScenarios } from "@/entities/scenario";
import { useSimulation } from "@/entities/simulation";
import type { BBox } from "@/shared/lib/geo";
import { useActiveNight } from "../ui/night-select";

/**
 * Scenarios plus the forecast for the selected night. Every console page calls
 * this, so they all share one cached simulation (and one simulation_id).
 */
export function useNightSimulation() {
  const night = useActiveNight();
  const scenarios = useScenarios();
  const simulation = useSimulation(scenarios.data ? night : null, scenarios.data?.defaults.n_particles);
  const b = scenarios.data?.bounds;
  const regionBBox: BBox | null = b ? [b.lon_min, b.lat_min, b.lon_max, b.lat_max] : null;
  return { night, scenarios, simulation, regionBBox };
}
