import type { ReactNode } from "react";
import type { Meta } from "@/shared/api";
import styles from "./badges.module.css";

/** Invented inputs are always labelled, in words, next to what they affect. */
export function SyntheticBadge({ label = "synthetic" }: { label?: string }) {
  return <span className={styles.synthetic}>{label}</span>;
}

/** "model · ERA5 · …" provenance line. Mock data is never presented as a forecast. */
export function DataSource({ meta, children }: { meta: Meta | undefined; children?: ReactNode }) {
  const isMock = meta?.source === "mock";
  return (
    <span className={styles.source}>
      <i className={isMock ? styles.dotMock : styles.dot} aria-hidden="true" />
      {/* One text box, so a long simulation id wraps under the text, not under the dot. */}
      <span className={styles.sourceText}>
        {isMock ? "mock data, not a forecast" : "model · ERA5"}
        {children}
      </span>
    </span>
  );
}
