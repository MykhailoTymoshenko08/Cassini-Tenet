import type { ReactNode } from "react";
import styles from "./console-layout.module.css";

/** Header, then the map on the left and the side panel on the right (stacked on narrow screens). */
export function ConsoleLayout({
  header,
  mapLabel,
  panelLabel,
  map,
  panel,
}: {
  header: ReactNode;
  mapLabel: string;
  panelLabel: string;
  map: ReactNode;
  panel: ReactNode;
}) {
  return (
    <div className={styles.root}>
      {header}
      <div className={styles.body}>
        <section aria-label={mapLabel} className={styles.map}>
          {map}
        </section>
        <aside aria-label={panelLabel} className={styles.panel}>
          {panel}
        </aside>
      </div>
    </div>
  );
}
