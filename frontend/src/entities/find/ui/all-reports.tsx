import type { LaunchStatsResponse } from "@/shared/api";
import { formatCoord } from "@/shared/lib/format";
import { Muted, PanelSection } from "@/shared/ui";

/**
 * "All field reports": launch-area evidence combined over every report with a back-track.
 * Aggregated evidence, not model training: the contract is explicit about that.
 */
export function AllReports({ stats }: { stats: LaunchStatsResponse }) {
  const top = stats.top_hotspots[0];
  const demo = stats.n_synthetic_finds;
  return (
    <PanelSection title="All field reports">
      <Muted size={14}>
        The launch picture combined from {stats.n_finds_used} field report{stats.n_finds_used === 1 ? "" : "s"}
        {demo > 0 && ` (${demo} of them demo map clicks)`}.
        {top &&
          ` Most likely launch area: ${formatCoord(top.lat, "N", "S", 3)} ${formatCoord(top.lon, "E", "W", 3)}, ${Math.round(top.share * 100)}% of the evidence within ${top.radius_km} km.`}
      </Muted>
    </PanelSection>
  );
}
