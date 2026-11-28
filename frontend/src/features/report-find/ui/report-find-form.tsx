import { useRef, useState, type FormEvent } from "react";
import { positionLine } from "@/entities/find";
import type { FieldFindRequest, FieldFindResponse, Scenarios } from "@/shared/api";
import { formatLatLon, vilniusLocalToIso, vilniusZoneName } from "@/shared/lib/format";
import { Button, ErrorAlert, SyntheticBadge } from "@/shared/ui";
import { useReportDraft, type FindType } from "../model/draft";
import { useReportFind } from "../model/use-report-find";
import styles from "./report-find-form.module.css";

const TYPES: { value: FindType; label: string }[] = [
  { value: "balloon", label: "Balloon" },
  { value: "drone", label: "Drone" },
  { value: "cache", label: "Stash" },
  { value: "pickup", label: "Collector caught" },
  { value: "unknown", label: "Not sure" },
];

/** The position line exactly as the contract words it; never "Galileo verified". */
const NOTE = { gnss: "GNSS (Galileo-enabled)", map_click: "Map click (demo)" } as const;

type Props = {
  scenarios: Scenarios | undefined;
  onReported: (res: FieldFindResponse) => void;
  /** Shown as a secondary button when given, e.g. "Start over". */
  onCancel?: () => void;
  cancelLabel?: string;
};

/**
 * "Report find": the guard at the cargo sends its position (phone GNSS, or a map click in the
 * demo) and the time; the server stores it and answers with the launch zone.
 */
export function ReportFindForm({ scenarios, onReported, onCancel, cancelLabel = "Cancel" }: Props) {
  const draft = useReportDraft();
  const mutation = useReportFind();
  const formRef = useRef<HTMLFormElement>(null);
  const [formError, setFormError] = useState<string | null>(null);

  const hasPosition = draft.lat !== null && draft.lon !== null;
  // The date is typed by hand, so only a complete YYYY-MM-DD picks the zone (EET/EEST).
  const zone = /^\d{4}-\d{2}-\d{2}$/.test(draft.date.trim())
    ? vilniusZoneName(new Date(`${draft.date.trim()}T12:00:00Z`))
    : "local time";

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (draft.lat === null || draft.lon === null) {
      return setFormError("Add the position first: use your location, or click the map where the cargo is.");
    }
    const b = scenarios?.bounds;
    if (b && (draft.lat < b.lat_min || draft.lat > b.lat_max || draft.lon < b.lon_min || draft.lon > b.lon_max)) {
      return setFormError(
        `This point is outside the area TENET covers (${b.lat_min}–${b.lat_max}° N, ${b.lon_min}–${b.lon_max}° E).`,
      );
    }
    const time = vilniusLocalToIso(draft.date, draft.time);
    if (!time) return setFormError("Enter the date and time the cargo was found.");
    if (Date.parse(time) > Date.now() + 10 * 60_000) {
      return setFormError("That time is still in the future. Enter when the cargo was actually found.");
    }
    const packs = draft.packs.trim() === "" ? null : Number(draft.packs);
    if (packs !== null && (!Number.isInteger(packs) || packs < 0)) {
      return setFormError("Packs must be a whole number, or leave it empty.");
    }

    setFormError(null);
    const body: FieldFindRequest = {
      lat: Math.round(draft.lat * 1e5) / 1e5,
      lon: Math.round(draft.lon * 1e5) / 1e5,
      time,
      accuracy_m: Math.max(1, Math.min(5000, draft.accuracyM ?? 15)),
      position_source: draft.source,
      type: draft.type,
      packs,
      notes: draft.notes.trim() === "" ? null : draft.notes.trim(),
      // Same key on a retry of the same report, a new one once anything changed.
      client_request_id: draft.mintRequestId(),
    };
    mutation.mutate(body, { onSuccess: onReported });
  };

  return (
    <form ref={formRef} className={styles.form} onSubmit={submit} noValidate>
      <div className={styles.head}>
        <h1 className={styles.title}>Report a find</h1>
        {hasPosition && draft.source === "map_click" && <SyntheticBadge />}
      </div>
      <p className={styles.lead}>
        Stand at the cargo and use your location. In a demo on a laptop, click the map where it was found.
      </p>

      <fieldset className={styles.block}>
        <legend className={styles.blockTitle}>Position</legend>
        <div className={styles.locateRow}>
          <Button
            variant="friendly"
            compact
            onClick={draft.useDeviceLocation}
            disabled={draft.locating}
            aria-describedby="report-position"
          >
            {draft.locating ? "Getting a fix…" : "Use my location"}
          </Button>
          <span className={styles.or}>or click the map</span>
        </div>
        <div id="report-position" className={styles.position} aria-live="polite">
          {hasPosition ? (
            <>
              <span className={styles.coords}>
                {formatLatLon(draft.lat!, draft.lon!)}
                {draft.source === "gnss" && draft.accuracyM != null && ` · ±${Math.round(draft.accuracyM)} m`}
              </span>
              <span className={styles.note}>{positionLine(NOTE[draft.source])}</span>
              {draft.source === "gnss" && (draft.accuracyM ?? 0) > 100 && (
                <span className={styles.warn}>The fix is rough (over 100 m). Wait a moment and try again for a better one.</span>
              )}
            </>
          ) : (
            <span className={styles.empty}>No position yet.</span>
          )}
        </div>
        {draft.geoError && (
          <p role="alert" className={styles.error}>
            {draft.geoError}
          </p>
        )}
      </fieldset>

      <div className={styles.grid}>
        <label className={styles.field}>
          Date
          <input
            className={styles.input}
            inputMode="numeric"
            placeholder="2025-10-05"
            value={draft.date}
            onChange={(e) => draft.set({ date: e.target.value })}
          />
        </label>
        <label className={styles.field}>
          Time, {zone}
          <input
            className={styles.input}
            inputMode="numeric"
            placeholder="HH:MM"
            value={draft.time}
            onChange={(e) => draft.set({ time: e.target.value })}
          />
        </label>
      </div>

      <fieldset className={styles.block}>
        <legend className={styles.fieldLegend}>What was found</legend>
        <div className={styles.chips}>
          {TYPES.map((t) => (
            <label key={t.value} className={draft.type === t.value ? `${styles.chip} ${styles.chipOn}` : styles.chip}>
              <input
                type="radio"
                name="find-type"
                value={t.value}
                checked={draft.type === t.value}
                onChange={() => draft.set({ type: t.value })}
              />
              {t.label}
            </label>
          ))}
        </div>
      </fieldset>

      <div className={styles.grid}>
        <label className={styles.field}>
          Cigarette packs
          <input
            className={styles.input}
            inputMode="numeric"
            placeholder="optional"
            value={draft.packs}
            onChange={(e) => draft.set({ packs: e.target.value })}
          />
        </label>
      </div>
      <label className={styles.field}>
        Notes
        <textarea
          className={styles.textarea}
          rows={2}
          maxLength={500}
          placeholder="optional, e.g. box under a pine, balloon torn"
          value={draft.notes}
          onChange={(e) => draft.set({ notes: e.target.value })}
        />
      </label>

      {formError && (
        <p role="alert" className={styles.error}>
          {formError}
        </p>
      )}
      {mutation.isError && (
        <ErrorAlert
          error={mutation.error}
          title="We couldn’t send the report"
          onRetry={() => formRef.current?.requestSubmit()}
          retrying={mutation.isPending}
        />
      )}

      <div className={onCancel ? styles.actions : styles.actionsSingle}>
        <Button type="submit" disabled={mutation.isPending || draft.locating}>
          {mutation.isPending ? "Sending and tracing back…" : "Send report"}
        </Button>
        {onCancel && (
          <Button variant="ghost" onClick={onCancel} disabled={mutation.isPending}>
            {cancelLabel}
          </Button>
        )}
      </div>
    </form>
  );
}
