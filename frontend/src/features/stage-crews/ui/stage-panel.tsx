import { agencyLabel } from "@/entities/scenario";
import type { ScenarioCrew, SimulationResponse } from "@/shared/api";
import { formatLatLon } from "@/shared/lib/format";
import { Button, CrewIcon, ErrorAlert, Muted, PanelSection, Segmented, SyntheticBadge } from "@/shared/ui";
import { DEFAULT_REACH_MIN, useStaging, useStagingStore } from "../model/staging";
import styles from "./stage-panel.module.css";

const pct = (share: number) => `${Math.round(share * 100)}%`;

/**
 * "Crews before dusk": the crews at their bases, and on request where to stage them for the
 * night (POST /stage), with how much of the forecast each staged crew can reach in time.
 */
export function StagePanel({ simulation, crews }: { simulation: SimulationResponse; crews: ScenarioCrew[] }) {
  const staging = useStaging(simulation.simulation_id, crews);
  const request = useStagingStore((s) => s.request);
  const showStaged = useStagingStore((s) => s.showStaged);
  const setShowStaged = useStagingStore((s) => s.setShowStaged);

  const data = staging.data;
  const byCrew = new Map((data?.staging_positions ?? []).map((p) => [p.crew_id, p]));
  const kpi = data?.kpi;
  const anySynthetic = crews.some((c) => c.synthetic);
  const reach = kpi?.reach_min ?? DEFAULT_REACH_MIN;

  return (
    <PanelSection title="Crews before dusk" aside={anySynthetic ? <SyntheticBadge /> : undefined}>
      {data && (
        <Segmented<"stations" | "staged">
          label="Crew positions on the map"
          framed
          value={showStaged ? "staged" : "stations"}
          onChange={(v) => setShowStaged(v === "staged")}
          options={[
            { value: "stations", label: "At bases" },
            { value: "staged", label: "Staged" },
          ]}
        />
      )}

      <ul className={styles.crews}>
        {crews.map((c) => {
          const p = byCrew.get(c.id);
          return (
            <li key={c.id} className={styles.crew}>
              <CrewIcon agency={c.agency} />
              <div className={styles.crewText}>
                <span className={styles.crewName}>
                  {c.name} <span className={styles.agency}>{agencyLabel(c.agency)}</span>
                </span>
                {p ? (
                  <span className={styles.mono}>
                    {p.from_base_km < 0.05
                      ? "stays at base"
                      : `moves ${p.from_base_km.toFixed(1)} km${p.drive_from_base_min != null ? ` · ${Math.round(p.drive_from_base_min)} min drive` : ""}`}
                    {` · +${pct(p.marginal_share)} of landings in reach`}
                  </span>
                ) : (
                  <span className={styles.mono}>
                    {c.base_name ? `${c.base_name} · ` : ""}
                    {formatLatLon(c.lat, c.lon, 3)}
                  </span>
                )}
              </div>
            </li>
          );
        })}
      </ul>

      {kpi && (
        <div className={styles.kpis}>
          <div className={styles.kpi}>
            <span className={styles.kpiLabel}>Landings within {reach} min of a crew</span>
            <span className={styles.kpiValue}>
              <span className={styles.before}>{pct(kpi.coverage_reach_stations)}</span> →{" "}
              <b>{pct(kpi.coverage_reach_forecast)}</b>
            </span>
          </div>
          <div className={styles.kpi}>
            <span className={styles.kpiLabel}>Mean time to a landing</span>
            <span className={styles.kpiValue}>
              <span className={styles.before}>{Math.round(kpi.mean_eta_min_stations)} min</span> →{" "}
              <b>{Math.round(kpi.mean_eta_min_forecast)} min</b>
            </span>
          </div>
          <Muted size={12}>
            At bases → staged for tonight’s forecast. Staged positions are hypothetical and the crews are synthetic;
            the move happens before the night and isn’t counted in any ETA.
          </Muted>
          {(data?.meta.warnings ?? []).map((w) => (
            <Muted key={w} size={12}>
              {w}
            </Muted>
          ))}
        </div>
      )}

      {staging.isError && (
        <ErrorAlert
          error={staging.error}
          title="We couldn’t stage the crews"
          onRetry={() => void staging.refetch()}
          retrying={staging.isFetching}
        />
      )}

      {!data && !staging.isError && (
        <Button variant="friendly" onClick={() => request(simulation.simulation_id)} disabled={staging.isFetching}>
          {staging.isFetching ? "Working out positions…" : "Stage crews for the night"}
        </Button>
      )}
    </PanelSection>
  );
}
