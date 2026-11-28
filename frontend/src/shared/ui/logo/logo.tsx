import styles from "./logo.module.css";

/** Hourglass mark: a wide forecast narrowing to one point, with the cargo on the ground. */
export function LogoMark({ size = 22 }: { size?: number }) {
  return (
    <svg className={styles.mark} viewBox="0 0 64 64" width={size} height={size} aria-hidden="true">
      <path d="M14 8H50L32 32Z" fill="none" stroke="currentColor" strokeWidth={5} />
      <path d="M32 32L50 56H14Z" fill="currentColor" />
    </svg>
  );
}

/** TENET wordmark; the second E is mirrored. */
export function Wordmark({ height = 15 }: { height?: number }) {
  return (
    <svg viewBox="0 0 189 46" width={(189 / 46) * height} height={height} role="img" aria-label="TENET">
      <path
        d="M3 6H31M17 6V43M48 3V43M45 6H69M45 23H65M45 40H69M86 43V3L106 43V3M141 3V43M144 6H120M144 23H124M144 40H120M158 6H186M172 6V43"
        fill="none"
        stroke="currentColor"
        strokeWidth={6}
        strokeLinejoin="miter"
      />
    </svg>
  );
}

export function Logo({ markSize = 22, wordHeight = 15 }: { markSize?: number; wordHeight?: number }) {
  return (
    <span className={styles.logo}>
      <LogoMark size={markSize} />
      <Wordmark height={wordHeight} />
    </span>
  );
}
