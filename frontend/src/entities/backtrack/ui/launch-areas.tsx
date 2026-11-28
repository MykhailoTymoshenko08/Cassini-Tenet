import type { BacktrackResponse } from "@/shared/api";
import { formatCoord, formatDuration } from "@/shared/lib/format";
import { Muted, PanelSection } from "@/shared/ui";
import styles from "./launch-areas.module.css";

function median(values: number[]): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.floor(sorted.length / 2)] ?? null;
}

/** "Most likely launch areas": the back-track's top hotspots and the median flight time. */
export function LaunchAreas({ data }: { data: BacktrackResponse }) {
  const flight = median(
    data.launch_points.features.map((f) => f.properties.flight_duration_min).filter((v): v is number => v !== null),
  );
  return (
    <PanelSection title="Most likely launch areas">
      <ul className={styles.list}>
        {data.top_hotspots.map((h) => (
          <li key={h.rank} className={styles.hotspot}>
            <span className={styles.rank}>{h.rank}</span>
            <div className={styles.rowText}>
              <span className={styles.rowTitle}>Launch area {h.rank}</span>
              <span className={styles.mono}>
                {formatCoord(h.lat, "N", "S", 3)} {formatCoord(h.lon, "E", "W", 3)} · within {h.radius_km} km
              </span>
            </div>
            <span className={styles.value}>{Math.round(h.share * 100)}%</span>
          </li>
        ))}
      </ul>
      <Muted size={12}>
        {flight !== null ? `Median flight ${formatDuration(flight)}. ` : ""}For briefings and diplomatic notes, not for
        targeting.
      </Muted>
    </PanelSection>
  );
}
