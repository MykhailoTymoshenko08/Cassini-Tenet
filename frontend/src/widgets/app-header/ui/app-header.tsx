import { NightSelect } from "@/features/select-night";
import { formatClock, vilniusZoneName } from "@/shared/lib/format";
import { Link, routes, useRoute, type RoutePath } from "@/shared/lib/router";
import { useNow } from "@/shared/lib/use-now";
import { Logo } from "@/shared/ui";
import { useHealth } from "../api/use-health";
import styles from "./app-header.module.css";

const MODES: { path: RoutePath; label: string }[] = [
  { path: routes.forecast, label: "Forecast" },
  { path: routes.intercept, label: "Intercept" },
  { path: routes.analytics, label: "Analytics" },
];

function ApiStatus() {
  const { data, isError } = useHealth();
  let label = "Connecting…";
  let hint: string | undefined;
  let dot = styles.dot;
  if (data) {
    label = data.model_backend === "mock" ? "Demo data" : "Live";
    hint =
      data.model_backend === "mock"
        ? "The server is running on demo data, not a real forecast."
        : `Connected to the server (v${data.version}).`;
    dot = `${styles.dot} ${data.model_backend === "mock" ? styles.mock : styles.online}`;
  } else if (isError) {
    label = "No connection";
    hint = "We can’t reach the server. We’ll keep trying every 30 seconds.";
    dot = `${styles.dot} ${styles.offline}`;
  }
  return (
    <span className={styles.status} title={hint} role="status">
      <span className={dot} aria-hidden="true" />
      {label}
    </span>
  );
}

/** Console header: logo, the three modes, the night and the local time. */
export function AppHeader() {
  const route = useRoute();
  const now = useNow();

  return (
    <header className={styles.root}>
      <Link to={routes.landing} aria-label="TENET home" className={styles.home}>
        <Logo />
      </Link>
      <nav aria-label="Modes" className={styles.nav}>
        {MODES.map((m) => (
          <Link
            key={m.path}
            to={m.path}
            aria-current={route === m.path ? "page" : undefined}
            className={route === m.path ? styles.modeActive : styles.mode}
          >
            {m.label}
          </Link>
        ))}
      </nav>
      <div className={styles.right}>
        <ApiStatus />
        <NightSelect />
        <span className={styles.clock}>
          {formatClock(now)} <span className={styles.zone}>{vilniusZoneName(now)}</span>
        </span>
      </div>
    </header>
  );
}
