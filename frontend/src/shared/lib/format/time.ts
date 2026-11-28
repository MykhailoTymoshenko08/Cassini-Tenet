/** Nights, contacts and finds are all in Lithuanian local time. */
export const VILNIUS_TZ = "Europe/Vilnius";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function parseDate(isoDate: string): Date {
  return new Date(`${isoDate}T12:00:00Z`);
}

/** "2025-10-04" → "4 → 5 Oct 2025" (the evening date and the morning after). */
export function formatNightRange(isoDate: string): string {
  const evening = parseDate(isoDate);
  const morning = new Date(evening.getTime() + 24 * 3600 * 1000);
  const d1 = evening.getUTCDate();
  const d2 = morning.getUTCDate();
  const m1 = MONTHS[evening.getUTCMonth()];
  const m2 = MONTHS[morning.getUTCMonth()];
  const y1 = evening.getUTCFullYear();
  const y2 = morning.getUTCFullYear();
  if (y1 !== y2) return `${d1} ${m1} ${y1} → ${d2} ${m2} ${y2}`;
  if (m1 !== m2) return `${d1} ${m1} → ${d2} ${m2} ${y2}`;
  return `${d1} → ${d2} ${m2} ${y2}`;
}

/** UTC offset of Vilnius at a given instant: "+03:00" in summer, "+02:00" in winter. */
export function vilniusOffset(at: Date): string {
  const part = new Intl.DateTimeFormat("en-US", { timeZone: VILNIUS_TZ, timeZoneName: "longOffset" })
    .formatToParts(at)
    .find((p) => p.type === "timeZoneName")?.value;
  const match = part?.match(/GMT([+-]\d{2}):?(\d{2})?/);
  if (!match) return "+02:00";
  return `${match[1]}:${match[2] ?? "00"}`;
}

/** "EEST" or "EET". */
export function vilniusZoneName(at: Date): string {
  return vilniusOffset(at) === "+03:00" ? "EEST" : "EET";
}

/** "23:41" in Vilnius time. */
export function formatClock(at: Date): string {
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: VILNIUS_TZ,
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(at);
}

/** "5 Oct 06:12" in Vilnius time. */
export function formatShortDateTime(at: Date): string {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: VILNIUS_TZ,
    day: "numeric",
    month: "short",
  }).format(at);
  return `${parts} ${formatClock(at)}`;
}

/**
 * Local "HH:MM" during the night that starts on `nightDate` to ISO 8601 with offset.
 * Times before noon belong to the morning after.
 */
export function localTimeToIso(nightDate: string, hhmm: string): string | null {
  const match = hhmm.trim().match(/^(\d{1,2}):(\d{2})$/);
  if (!match) return null;
  const hours = Number(match[1]);
  const minutes = Number(match[2]);
  if (hours > 23 || minutes > 59) return null;

  const day = parseDate(nightDate);
  if (hours < 12) day.setUTCDate(day.getUTCDate() + 1);
  const date = day.toISOString().slice(0, 10);
  const offset = vilniusOffset(day);
  return `${date}T${String(hours).padStart(2, "0")}:${match[2]}:00${offset}`;
}
