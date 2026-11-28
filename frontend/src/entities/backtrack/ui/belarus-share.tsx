import type { BacktrackResponse } from "@/shared/api";
import { Muted, PanelSection, Stat } from "@/shared/ui";

const fmt = (n: number) => n.toLocaleString("en-US").replace(/,/g, "\u00a0"); // no-break thin grouping, as elsewhere

/**
 * Share of ALL backward tracks that end in Belarus. The model keeps only Belarus endpoints as
 * launch points, so share_in_belarus is 1 by construction and is not shown as a result.
 */
export function BelarusShare({ data }: { data: BacktrackResponse }) {
  const shown = data.launch_points.features.length;
  if (data.share_in_belarus_all == null || data.n_traced == null) {
    // backtracks stored before the totals existed: state only what is known
    return (
      <PanelSection>
        <Muted size={14}>{fmt(shown)} traced-back launch points in Belarus are shown on the map.</Muted>
      </PanelSection>
    );
  }
  const kept = data.n_launch_points ?? shown;
  return (
    <PanelSection>
      <Stat value={`${Math.round(data.share_in_belarus_all * 100)}%`} tone="friendly">
        of {fmt(data.n_traced)} backward tracks end in Belarus
      </Stat>
      <Muted size={12}>
        {kept === shown
          ? `All ${fmt(kept)} launch points in Belarus are drawn on the map.`
          : `${fmt(shown)} of the ${fmt(kept)} launch points in Belarus are drawn on the map.`}
      </Muted>
    </PanelSection>
  );
}
