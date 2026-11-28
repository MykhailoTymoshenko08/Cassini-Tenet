import { useEffect } from "react";
import { useScenarios } from "@/entities/scenario";
import { useSession } from "@/entities/session";
import { formatNightRange } from "@/shared/lib/format";
import styles from "./night-select.module.css";

/** The selected night; picks the first scenario night when none is chosen yet. */
export function useActiveNight(): string | null {
  const { data } = useScenarios();
  const night = useSession((s) => s.night);
  const setNight = useSession((s) => s.setNight);
  const first = data?.nights[0]?.night;

  useEffect(() => {
    if (!night && first) setNight(first);
  }, [night, first, setNight]);

  return night ?? first ?? null;
}

export function NightSelect() {
  const { data, isError } = useScenarios();
  const night = useActiveNight();
  const setNight = useSession((s) => s.setNight);

  return (
    <label className={styles.label}>
      Night
      <select
        className={styles.select}
        value={night ?? ""}
        disabled={!data}
        onChange={(e) => setNight(e.target.value)}
      >
        {!data && <option value="">{isError ? "Couldn’t load nights" : "Loading…"}</option>}
        {data?.nights.map((n) => (
          <option key={n.night} value={n.night} title={n.label}>
            {formatNightRange(n.night)}
          </option>
        ))}
      </select>
    </label>
  );
}
