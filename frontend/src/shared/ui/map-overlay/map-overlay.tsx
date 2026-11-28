import type { ReactNode } from "react";
import styles from "./map-overlay.module.css";

type Corner = "top-left" | "bottom-left";

/** Translucent box floating over the map: legends, view toggles. */
export function MapOverlay({ corner = "bottom-left", children }: { corner?: Corner; children: ReactNode }) {
  return <div className={`${styles.overlay} ${styles[corner]}`}>{children}</div>;
}

export function LegendRow({ swatch, children }: { swatch: ReactNode; children: ReactNode }) {
  return (
    <div className={styles.row}>
      <span className={styles.swatch} aria-hidden="true">
        {swatch}
      </span>
      {children}
    </div>
  );
}

export function LineSwatch({ color, width = 2, dash, opacity = 1 }: { color: string; width?: number; dash?: string; opacity?: number }) {
  return (
    <svg width="24" height="10">
      <path d="M1 5h22" stroke={color} strokeWidth={width} strokeDasharray={dash} strokeOpacity={opacity} />
    </svg>
  );
}

/** Two-way switch drawn as a segmented control. */
export function Segmented<T extends string>({
  label,
  value,
  options,
  onChange,
  framed = false,
}: {
  label: string;
  value: T;
  options: { value: T; label: string; disabled?: boolean }[];
  onChange: (value: T) => void;
  /** Outline it, for use on the side panel rather than over the map. */
  framed?: boolean;
}) {
  return (
    <div role="group" aria-label={label} className={framed ? `${styles.segmented} ${styles.framed}` : styles.segmented}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={value === o.value}
          disabled={o.disabled}
          className={value === o.value ? styles.segmentOn : styles.segment}
          onClick={() => onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}
