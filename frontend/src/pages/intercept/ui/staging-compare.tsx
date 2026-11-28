import type { PlanResponse, Scenarios } from "@/shared/api";
import { Muted, PanelSection } from "@/shared/ui";
import styles from "./staging-compare.module.css";

const pct = (share: number | null | undefined) => (share == null ? "—" : `${Math.round(share * 100)}%`);

/**
 * Bases vs forecast staging for this contact (plan with compare_staging): who goes to the cargo,
 * how fast, and how much of the forecast was in reach. No collector arrival is predicted
 * (contract rev 13), so there is no race margin here.
 */
export function StagingCompare({
  plan,
  scenarios,
  requested,
}: {
  plan: PlanResponse;
  scenarios: Scenarios;
  /** What the operator asked for, to explain a fallback to bases. */
  requested: "stations" | "forecast";
}) {
  const cmp = plan.staging_comparison;
  if (!cmp) return null;
  const used = plan.staging_used ?? null;
  const fellBack = requested === "forecast" && used === "stations";
  const warnings = plan.meta.warnings ?? [];
  const name = (id: string | null | undefined) =>
    id ? (scenarios.crews.find((c) => c.id === id)?.name ?? id) : "—";

  const cols = [
    { key: "stations" as const, label: "Bases", data: cmp.stations },
    { key: "forecast" as const, label: "Forecast staging", data: cmp.forecast },
  ];

  return (
    <PanelSection title="Bases vs forecast staging">
      {fellBack && (
        <p role="status" className={styles.notice}>
          Forecast staging isn’t available on this server (it needs the real road network), so the crews started from
          their bases and both columns show the same plan.
        </p>
      )}
      <div className={styles.wrap}>
        <table className={styles.table}>
          <thead>
            <tr>
              <th scope="col">
                <span className={styles.srOnly}>Measure</span>
              </th>
              {cols.map((c) => (
                <th key={c.key} scope="col" className={c.key === used ? styles.used : undefined}>
                  {c.label}
                  {c.key === used && <span className={styles.usedTag}>used</span>}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row">Crew at the cargo</th>
              {cols.map((c) => (
                <td key={c.key}>{name(c.data.cargo_crew_id)}</td>
              ))}
            </tr>
            <tr>
              <th scope="row">Time to the cargo</th>
              {cols.map((c) => (
                <td key={c.key} className={styles.num}>
                  {Math.round(c.data.cargo_eta_min)} min
                </td>
              ))}
            </tr>
            <tr>
              <th scope="row">Forecast in reach</th>
              {cols.map((c) => (
                <td key={c.key} className={styles.num}>
                  {pct(c.data.coverage_reach)}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
      <Muted size={12}>
        Forecast staging moves crews before the night so likely landings are within reach. It is planned on the
        forecast before any radar contact, so it can do worse on a particular contact. Positions are hypothetical.
      </Muted>
      {warnings.length > 0 && (
        <ul className={styles.warnings}>
          {warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}
    </PanelSection>
  );
}
