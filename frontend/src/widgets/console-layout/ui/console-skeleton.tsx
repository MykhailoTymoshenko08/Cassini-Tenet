import { LogoMark, Wordmark } from "@/shared/ui/logo";
import { Skeleton, SkeletonGroup, SkeletonSection, SkeletonText } from "@/shared/ui/skeleton";
import { ConsoleLayout } from "./console-layout";
import styles from "./console-layout.module.css";

/**
 * The console's frame while its code downloads: real header shape and logo,
 * an empty map area and a generic panel. Light on purpose: no API, no map library.
 */
export function ConsoleSkeleton() {
  return (
    <ConsoleLayout
      header={
        <header className={styles.skeletonHeader}>
          <span className={styles.skeletonLogo}>
            <LogoMark size={22} />
            <Wordmark height={15} />
          </span>
          <span className={styles.skeletonNav}>
            <Skeleton width={58} height={12} />
            <Skeleton width={62} height={12} />
            <Skeleton width={64} height={12} />
          </span>
          <span className={styles.skeletonRight}>
            <Skeleton width={150} height={36} />
            <Skeleton width={84} height={20} />
          </span>
        </header>
      }
      mapLabel="Map"
      panelLabel="Panel"
      map={<div className={styles.skeletonMap} />}
      panel={
        <SkeletonGroup label="Opening the console…">
          <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <Skeleton width="58%" height={28} />
            <SkeletonText lines={3} height={15} />
          </div>
          <SkeletonSection>
            <Skeleton width={64} height={28} />
            <Skeleton width={240} height={44} />
          </SkeletonSection>
          <SkeletonSection>
            <Skeleton height={10} />
            <Skeleton width="80%" height={13} />
          </SkeletonSection>
        </SkeletonGroup>
      }
    />
  );
}
