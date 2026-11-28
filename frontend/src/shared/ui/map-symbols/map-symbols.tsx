import type { ReactNode } from "react";
import styles from "./map-symbols.module.css";

/**
 * Map symbols after APP-6: a rectangle for our crews, a diamond for the other
 * side, an open chevron for a suspect air track. Each renders around (0, 0),
 * the marker's anchor, so it can be placed with a react-map-gl `Marker`.
 */

const BG = "#0B1626";
const TEXT = "#E6E8EB";
const MUTED = "#8C939E";
const HOSTILE = "#C8102E";
const HOSTILE_SOFT = "#C8102E";
const FRIENDLY = "#4C8DFF";
const FRIENDLY_SOFT = "#9CC0FF";

/** One typeface; MONO marks the tabular-figure labels (coordinates, ETAs, shares). */
const SANS = "Montserrat, sans-serif";
const MONO = SANS;

/** Zero-size anchor; the SVG overflows it in every direction. */
function Pin({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className={styles.pin} role="img" aria-label={label}>
      <svg className={styles.svg} width="1" height="1" aria-hidden="true">
        {children}
      </svg>
    </div>
  );
}

type Side = "start" | "end";

function Label({
  x,
  y,
  side = "start",
  fill,
  mono = false,
  size = 14,
  weight = 600,
  children,
}: {
  x: number;
  y: number;
  side?: Side;
  fill: string;
  mono?: boolean;
  size?: number;
  weight?: number;
  children: ReactNode;
}) {
  return (
    <text
      x={side === "start" ? x : -x}
      y={y}
      textAnchor={side}
      fontFamily={mono ? MONO : SANS}
      style={mono ? { fontVariantNumeric: "tabular-nums" } : undefined}
      fontWeight={mono ? 400 : weight}
      fontSize={size}
      fill={fill}
      paintOrder="stroke"
      stroke={BG}
      strokeWidth={4}
    >
      {children}
    </text>
  );
}

export function CrewSymbol({ label, lead = false, side = "start" }: { label: string; lead?: boolean; side?: Side }) {
  return (
    <Pin label={`Crew ${label}`}>
      <rect
        x={-15}
        y={-10}
        width={30}
        height={20}
        fill={FRIENDLY}
        fillOpacity={lead ? 0.9 : 0.22}
        stroke={FRIENDLY}
        strokeWidth={2}
      />
      <text x={0} y={4.5} textAnchor="middle" fontFamily={MONO} fontWeight={500} fontSize={11} fill={lead ? BG : FRIENDLY_SOFT}>
        BG
      </text>
      <text x={0} y={-15} textAnchor="middle" fontFamily={MONO} fontSize={11} fill={FRIENDLY_SOFT}>
        Ø
      </text>
      <Label x={22} y={5} side={side} fill={FRIENDLY_SOFT}>
        {label}
      </Label>
    </Pin>
  );
}

export function CollectorSymbol({ label }: { label: string }) {
  return (
    <Pin label={label}>
      <path d="M0,-13 L13,0 L0,13 L-13,0 Z" fill={HOSTILE} fillOpacity={0.22} stroke={HOSTILE} strokeWidth={2} />
      <circle cx={-5} cy={18} r={2.2} fill="none" stroke={HOSTILE} strokeWidth={1.4} />
      <circle cx={5} cy={18} r={2.2} fill="none" stroke={HOSTILE} strokeWidth={1.4} />
      <Label x={20} y={5} fill={HOSTILE_SOFT}>
        {label}
      </Label>
    </Pin>
  );
}

/** Pin whose tip sits on the anchor. `late`: no crew can get there before the collectors (greyed, dashed). */
export function CheckpointSymbol({
  rank,
  label,
  side = "start",
  late = false,
}: {
  rank: number;
  label: string;
  side?: Side;
  late?: boolean;
}) {
  const stroke = late ? MUTED : FRIENDLY;
  const ink = late ? MUTED : FRIENDLY_SOFT;
  return (
    <Pin label={late ? `${label}, no crew in time` : label}>
      <path
        d="M0,0 L-9,-15 A11 11 0 1 1 9,-15 Z"
        fill={BG}
        stroke={stroke}
        strokeWidth={2.2}
        strokeDasharray={late ? "3 2" : undefined}
      />
      <text x={0} y={-18} textAnchor="middle" fontFamily={MONO} fontWeight={500} fontSize={12} fill={ink}>
        {rank}
      </text>
      <Label x={16} y={-14} side={side} fill={ink} mono size={12}>
        {label}
      </Label>
    </Pin>
  );
}

export function RadarSymbol({ label = "Radar contact · SUSP" }: { label?: string }) {
  return (
    <Pin label={label}>
      <path
        d="M-12,6 L-12,-2 L0,-14 L12,-2 L12,6"
        fill={HOSTILE}
        fillOpacity={0.18}
        stroke={HOSTILE}
        strokeWidth={2}
        strokeDasharray="4 2"
      />
      <circle r={2.4} fill={TEXT} />
      <Label x={22} y={4} fill={TEXT} mono size={12}>
        {label}
      </Label>
    </Pin>
  );
}

export function AirportSymbol({ label }: { label: string }) {
  return (
    <Pin label={label}>
      <path
        d="M0,-11 v22 M-9,1 l9,-5 9,5 M-5,10 l5,-2 5,2"
        fill="none"
        stroke={HOSTILE}
        strokeWidth={2}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <Label x={16} y={4} fill={HOSTILE_SOFT} mono size={12}>
        {label}
      </Label>
    </Pin>
  );
}

/** Filled diamond: a position from Galileo or geocoding. Dashed: approximate. */
export function FindSymbol({ exact, label, selected = false }: { exact: boolean; label?: string; selected?: boolean }) {
  const r = selected ? 11 : 8;
  return (
    <Pin label={label ?? (exact ? "Find" : "Find, approximate")}>
      {exact || selected ? (
        <path d={`M0,${-r} L${r},0 L0,${r} L${-r},0 Z`} fill={TEXT} stroke={BG} strokeWidth={2} />
      ) : (
        <path
          d={`M0,${-r} L${r},0 L0,${r} L${-r},0 Z`}
          fill={BG}
          stroke={TEXT}
          strokeWidth={1.4}
          strokeDasharray="2.5 2"
        />
      )}
      {label && (
        <Label x={r + 8} y={5} side="end" fill={TEXT}>
          {label}
        </Label>
      )}
    </Pin>
  );
}

export function HotspotSymbol({ rank, label }: { rank: number; label: string }) {
  return (
    <Pin label={`Launch area ${rank}, ${label}`}>
      <circle r={14} fill={BG} stroke={FRIENDLY} strokeWidth={2} />
      <text x={0} y={5.5} textAnchor="middle" fontFamily={SANS} fontWeight={700} fontSize={15} fill={FRIENDLY_SOFT}>
        {rank}
      </text>
      <Label x={22} y={5} fill={FRIENDLY_SOFT} mono size={12}>
        {label}
      </Label>
    </Pin>
  );
}

/** Two-line caption to the left of the target sector. */
export function TargetLabel({ title, note }: { title: string; note?: string }) {
  return (
    <Pin label={title}>
      <Label x={22} y={-8} side="end" fill={TEXT} size={15}>
        {title}
      </Label>
      {note && (
        <Label x={22} y={9} side="end" fill={MUTED} mono size={12}>
          {note}
        </Label>
      )}
    </Pin>
  );
}

/** Small icon for panel rows: the crew frame alone. */
export function CrewIcon({ lead = false }: { lead?: boolean }) {
  return (
    <svg viewBox="0 0 34 24" width="34" height="24" aria-hidden="true">
      <rect x="3" y="4" width="28" height="18" fill={FRIENDLY} fillOpacity={lead ? 0.9 : 0.22} stroke={FRIENDLY} strokeWidth="2" />
      <text x="17" y="17" textAnchor="middle" fontFamily={MONO} fontSize="10" fill={lead ? BG : FRIENDLY_SOFT}>
        BG
      </text>
    </svg>
  );
}
