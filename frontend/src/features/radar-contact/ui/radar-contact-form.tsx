import { useEffect, useRef, useState, type FormEvent } from "react";
import type { Scenarios, SimulationResponse } from "@/shared/api";
import { localTimeToIso, vilniusZoneName } from "@/shared/lib/format";
import { useSession } from "@/entities/session";
import { Button, ErrorAlert, Segmented, SyntheticBadge } from "@/shared/ui";
import type { StagingMode } from "@/shared/api";
import { draftPosition, useContactDraft } from "../model/draft";
import { usePlanOptions } from "../model/plan-options";
import { useNarrowAndPlan } from "../model/use-narrow-and-plan";
import styles from "./radar-contact-form.module.css";

type Props = {
  simulation: SimulationResponse | undefined;
  scenarios: Scenarios | undefined;
  /** Called once the zone is narrowed and the plan is ready. */
  onDone?: () => void;
};

function validate(lat: number, lon: number, bounds: Scenarios["bounds"] | undefined): string | null {
  if (!bounds) return null;
  if (lat < bounds.lat_min || lat > bounds.lat_max || lon < bounds.lon_min || lon > bounds.lon_max) {
    return `This point is outside the area TENET covers (${bounds.lat_min}–${bounds.lat_max}° N, ${bounds.lon_min}–${bounds.lon_max}° E). Click the map to pick a point inside it.`;
  }
  return null;
}

export function RadarContactForm({ simulation, scenarios, onDone }: Props) {
  const draft = useContactDraft();
  const mutation = useNarrowAndPlan();
  const staging = usePlanOptions((s) => s.staging);
  const setStaging = usePlanOptions((s) => s.setStaging);
  const [formError, setFormError] = useState<string | null>(null);
  const formRef = useRef<HTMLFormElement>(null);

  const assimilation = useSession((s) => s.assimilation);
  const chainRoot = useSession((s) => s.chainRoot);
  const nContacts = useSession((s) => s.nContacts);
  const clearIntercept = useSession((s) => s.clearIntercept);
  // contacts chain on the previous result of this night's forecast
  const chained = !!simulation && !!assimilation && chainRoot === simulation.simulation_id;
  const step = chained ? nContacts : 0;
  const lostAlready = chained && !!assimilation?.observation.last_contact;

  const defaultSigma = scenarios?.defaults.sigma_km ?? 1.5;
  useEffect(() => {
    if (!simulation) return;
    const key = `${simulation.simulation_id}#${step}`;
    if (draft.prefilledFor !== key) {
      const night = scenarios?.nights.find((n) => n.night === simulation.night);
      const track = night?.demo_observations ?? (night?.demo_observation ? [night.demo_observation] : []);
      draft.prefill(simulation, defaultSigma, track[step], key);
    }
  }, [simulation, scenarios, defaultSigma, draft, step]);

  const zone = simulation ? vilniusZoneName(new Date(`${simulation.night}T22:00:00Z`)) : "local";

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!simulation || !scenarios) return;
    const pos = draftPosition(draft);
    if (!pos) return setFormError("Enter the position as decimal degrees, for example 54.4200 and 25.1000 — or click the map.");
    const outside = validate(pos.lat, pos.lon, scenarios.bounds);
    if (outside) return setFormError(outside);
    const time = localTimeToIso(simulation.night, draft.time);
    if (!time) return setFormError("Enter the time as hours and minutes, for example 23:41.");
    const altitude = draft.altitude.trim() === "" ? null : Number(draft.altitude);
    if (altitude !== null && Number.isNaN(altitude)) return setFormError("Enter the altitude in metres, for example 4800, or leave it empty.");

    setFormError(null);
    mutation.mutate(
      {
        simulationId: chained && assimilation ? assimilation.simulation_id : simulation.simulation_id,
        chainRoot: simulation.simulation_id,
        nContacts: step + 1,
        observation: {
          ...pos,
          time,
          altitude_m: altitude,
          sigma_km: draft.sigmaKm,
          synthetic: true,
          last_contact: draft.lastContact,
        },
        crews: scenarios.crews,
        nCheckpoints: scenarios.defaults.n_checkpoints,
        staging,
        targetLevel: scenarios.defaults.target_level,
      },
      { onSuccess: () => onDone?.() },
    );
  };

  const ready = !!simulation && !!scenarios;

  return (
    <form ref={formRef} className={styles.form} onSubmit={submit} noValidate>
      <div className={styles.head}>
        <h1 className={styles.title}>{step === 0 ? "Radar contact" : `Radar contact ${step + 1}`}</h1>
        <SyntheticBadge />
      </div>
      <div className={styles.grid}>
        <label className={styles.field}>
          Latitude
          <input
            className={styles.input}
            inputMode="decimal"
            value={draft.lat}
            onChange={(e) => draft.set({ lat: e.target.value })}
          />
        </label>
        <label className={styles.field}>
          Longitude
          <input
            className={styles.input}
            inputMode="decimal"
            value={draft.lon}
            onChange={(e) => draft.set({ lon: e.target.value })}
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
        <label className={styles.field}>
          Altitude, m
          <input
            className={styles.input}
            inputMode="numeric"
            placeholder="optional"
            value={draft.altitude}
            onChange={(e) => draft.set({ altitude: e.target.value })}
          />
        </label>
      </div>
      <label className={styles.field}>
        <span className={styles.rangeHead}>
          Position error, 1σ<b>{draft.sigmaKm.toFixed(1)} km</b>
        </span>
        <input
          type="range"
          className={styles.range}
          min={0.5}
          max={5}
          step={0.5}
          value={draft.sigmaKm}
          onChange={(e) => draft.set({ sigmaKm: Number(e.target.value) })}
        />
      </label>
      <label className={styles.check}>
        <input type="checkbox" checked={draft.lastContact} onChange={(e) => draft.set({ lastContact: e.target.checked })} />
        Contact lost here: the balloon started descending
      </label>
      <div className={styles.field}>
        Crews start from
        <Segmented<StagingMode>
          label="Crews start from"
          framed
          value={staging}
          onChange={setStaging}
          options={[
            { value: "stations", label: "Bases" },
            { value: "forecast", label: "Forecast staging" },
          ]}
        />
      </div>
      <span className={styles.hint}>
        {chained
          ? `${nContacts} contact${nContacts === 1 ? "" : "s"} applied. Each new contact narrows the current zone.`
          : "Click the map to place the contact."}
      </span>
      {formError && (
        <p role="alert" className={styles.formError}>
          {formError}
        </p>
      )}
      {mutation.isError && (
        <ErrorAlert
          error={mutation.error}
          title="We couldn’t narrow the zone"
          onRetry={() => formRef.current?.requestSubmit()}
          retrying={mutation.isPending}
        />
      )}
      <Button type="submit" disabled={!ready || mutation.isPending || lostAlready}>
        {mutation.isPending ? "Narrowing the zone…" : step === 0 ? "Narrow the zone and plan" : "Add contact and re-plan"}
      </Button>
      {chained && (
        <button type="button" className={styles.reset} onClick={clearIntercept} disabled={mutation.isPending}>
          Start over from the forecast
        </button>
      )}
    </form>
  );
}
