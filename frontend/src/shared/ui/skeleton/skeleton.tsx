import type { CSSProperties, ReactNode } from "react";
import styles from "./skeleton.module.css";

type Size = number | string;

const px = (v: Size | undefined) => (typeof v === "number" ? `${v}px` : v);

/** One grey placeholder block with a soft sweep. Purely visual: wrap groups in `SkeletonGroup`. */
export function Skeleton({
  width = "100%",
  height = 14,
  round = false,
  style,
}: {
  width?: Size;
  height?: Size;
  round?: boolean;
  style?: CSSProperties;
}) {
  return (
    <span
      className={round ? `${styles.block} ${styles.round}` : styles.block}
      style={{ width: px(width), height: px(height), ...style }}
      aria-hidden="true"
    />
  );
}

/** Lines of text; the last one is shorter, like a real paragraph. */
export function SkeletonText({ lines = 2, height = 14, gap = 8 }: { lines?: number; height?: number; gap?: number }) {
  return (
    <span className={styles.stack} style={{ gap }} aria-hidden="true">
      {Array.from({ length: lines }, (_, i) => (
        <Skeleton key={i} height={height} width={i === lines - 1 && lines > 1 ? "62%" : "100%"} />
      ))}
    </span>
  );
}

/**
 * A loading region: announces `label` to screen readers once and lays its
 * placeholders out in a column.
 */
export function SkeletonGroup({ label, gap = 24, children }: { label: string; gap?: number; children: ReactNode }) {
  return (
    <div className={styles.group} style={{ gap }} role="status" aria-live="polite" aria-busy="true">
      <span className={styles.srOnly}>{label}</span>
      {children}
    </div>
  );
}

/** A panel section placeholder: rule on top, a heading bar, then the given content. */
export function SkeletonSection({ title = "46%", children }: { title?: Size; children?: ReactNode }) {
  return (
    <div className={styles.section} aria-hidden="true">
      <Skeleton width={title} height={18} />
      {children}
    </div>
  );
}
