import type { ReactNode } from "react";
import type { Meta } from "@/shared/api";
import styles from "./badges.module.css";

/** Invented inputs are always labelled, in words, next to what they affect. */
export function SyntheticBadge({ label = "synthetic" }: { label?: string }) {
  return <span className={styles.synthetic}>{label}</span>;
}

/** Words for each meta.source value: the label follows the API, never the other way round. */
export const SOURCE_LABEL: Record<Meta["source"], string> = {
  era5_backtest: "model · ERA5 back-test",
  demo_cached: "model · ERA5, precomputed demo",
  model: "model",
  mock: "mock data, not a forecast",
};

/** Provenance line from meta.source. Mock data is never presented as a forecast. */
export function DataSource({ meta, children }: { meta: Meta | undefined; children?: ReactNode }) {
  const source = meta?.source ?? "mock";
  return (
    <span className={styles.source}>
      <i className={source === "mock" ? styles.dotMock : styles.dot} aria-hidden="true" />
      {/* One text box, so a long simulation id wraps under the text, not under the dot. */}
      <span className={styles.sourceText}>
        {SOURCE_LABEL[source] ?? source}
        {children}
      </span>
    </span>
  );
}
