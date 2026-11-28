import type { ContourCollection } from "@/shared/api";
import { formatArea } from "@/shared/lib/format";
import { LegendRow, LineSwatch, MapOverlay } from "@/shared/ui";
import { contourArea } from "../lib/zones";
import styles from "./zone-legend.module.css";

const ROWS = [
  { level: 0.5, label: "Half of landings", swatch: <LineSwatch color="#C8102E" width={1.5} />, strong: false },
  { level: 0.8, label: "80% of landings", swatch: <LineSwatch color="#C8102E" width={3} />, strong: true },
  { level: 0.95, label: "95% of landings", swatch: <LineSwatch color="#C8102E" width={1.5} dash="5 3" />, strong: false },
];

export function ZoneLegend({ contours }: { contours: ContourCollection }) {
  return (
    <MapOverlay corner="bottom-left">
      {ROWS.map((r) => {
        const area = contourArea(contours, r.level);
        if (area === undefined) return null;
        return (
          <LegendRow key={r.level} swatch={r.swatch}>
            <span className={r.strong ? styles.labelStrong : styles.label}>{r.label}</span>
            <span className={r.strong ? styles.area : styles.areaMuted}>{formatArea(area)}</span>
          </LegendRow>
        );
      })}
    </MapOverlay>
  );
}
