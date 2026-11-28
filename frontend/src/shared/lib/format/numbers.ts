/** Non-breaking space used as the thousands separator: "1 365 km²". */
const NBSP = " ";

function groupThousands(value: number): string {
  return String(value).replace(/\B(?=(\d{3})+(?!\d))/g, NBSP);
}

/** "8.0 km²" below 10, "1 365 km²" above. */
export function formatArea(km2: number): string {
  const text = km2 < 10 ? km2.toFixed(1) : groupThousands(Math.round(km2));
  return `${text}${NBSP}km²`;
}

/** Share in 0..1 to a whole percent: 0.412 → "41%". */
export function formatPct(share: number): string {
  return `${Math.round(share * 100)}%`;
}

/** "29′" */
export function formatMinutes(minutes: number): string {
  return `${Math.round(minutes)}′`;
}

/** Minutes to "2 h 05 min". */
export function formatDuration(minutes: number): string {
  const total = Math.round(minutes);
  const h = Math.floor(total / 60);
  const m = total % 60;
  return h > 0 ? `${h} h ${String(m).padStart(2, "0")} min` : `${m} min`;
}

export function formatCoord(value: number, positive: string, negative: string, digits: number): string {
  return `${Math.abs(value).toFixed(digits)}${NBSP}${value >= 0 ? positive : negative}`;
}

/** "54.4310 N 25.0776 E" */
export function formatLatLon(lat: number, lon: number, digits = 4): string {
  return `${formatCoord(lat, "N", "S", digits)} ${formatCoord(lon, "E", "W", digits)}`;
}
