import type { ReactNode } from "react";
import { describeError } from "@/shared/api";
import styles from "./panel.module.css";

/**
 * A block of the side panel: a rule, 20 px, the title, then the content. Title-to-content and
 * item-to-item spacing is 12 px in every section, so the panel reads at one rhythm.
 */
export function PanelSection({
  title,
  aside,
  gap = 12,
  children,
}: {
  title?: ReactNode;
  aside?: ReactNode;
  gap?: number;
  children?: ReactNode;
}) {
  return (
    <div className={styles.section} style={{ gap }}>
      {title !== undefined && (
        <div className={styles.titleRow}>
          <span className={styles.title}>{title}</span>
          {aside}
        </div>
      )}
      {children}
    </div>
  );
}

/** Big number with a caption next to it: "41% of simulated tracks…". */
export function Stat({ value, tone, children }: { value: ReactNode; tone?: "hostile" | "friendly"; children: ReactNode }) {
  const cls = tone === "hostile" ? styles.hostile : tone === "friendly" ? styles.friendly : "";
  return (
    <div className={styles.stat}>
      <span className={`${styles.statValue} ${cls}`}>{value}</span>
      <span className={styles.statCaption}>{children}</span>
    </div>
  );
}

export type ShareItem = { key: string; label: string; share: number; color: string; strong?: boolean };

/** Stacked bar with a legend underneath; `swatches` puts each segment's colour next to its label. */
export function ShareBar({ items, swatches = false }: { items: ShareItem[]; swatches?: boolean }) {
  return (
    <>
      <div className={styles.bar} aria-hidden="true">
        {items
          .filter((i) => i.share > 0)
          .map((i) => (
            <div key={i.key} style={{ width: `${i.share * 100}%`, background: i.color }} />
          ))}
      </div>
      <div className={styles.legend}>
        {items.map((i) => (
          <span key={i.key} className={swatches ? styles.legendItem : undefined}>
            {swatches && <i className={styles.swatch} style={{ background: i.color }} aria-hidden="true" />}
            {i.label} <b>{Math.round(i.share * 100)}%</b>
          </span>
        ))}
      </div>
    </>
  );
}

export function Muted({ children, size = 14 }: { children: ReactNode; size?: number }) {
  return (
    <p className={styles.muted} style={{ fontSize: size }}>
      {children}
    </p>
  );
}

/**
 * An error in plain words: what went wrong, what to do, and a way to do it.
 * The status, code and request id stay out of the way under "Technical details".
 */
export function ErrorAlert({
  error,
  title,
  onRetry,
  retrying = false,
}: {
  error: unknown;
  /** What the person was trying to do, e.g. "We couldn’t run the forecast". */
  title: string;
  onRetry?: () => void;
  retrying?: boolean;
}) {
  const { message, action, technical } = describeError(error);
  return (
    <div role="alert" className={styles.alert}>
      <b>{title}</b>
      <span className={styles.alertMessage}>{message}</span>
      {action === "retry" && onRetry && (
        <button type="button" className={styles.alertAction} onClick={onRetry} disabled={retrying}>
          {retrying ? "Trying again…" : "Try again"}
        </button>
      )}
      {action === "reload" && (
        <button type="button" className={styles.alertAction} onClick={() => window.location.reload()}>
          Reload the page
        </button>
      )}
      <details className={styles.alertDetails}>
        <summary>Technical details</summary>
        <pre>{technical}</pre>
      </details>
    </div>
  );
}

export function Loading({ children = "Loading…" }: { children?: ReactNode }) {
  return (
    <p className={styles.loading} aria-live="polite">
      {children}
    </p>
  );
}
