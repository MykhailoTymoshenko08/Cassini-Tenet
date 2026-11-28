import { Skeleton, SkeletonGroup, SkeletonSection, SkeletonText } from "@/shared/ui/skeleton";

/** Night summary panel while the forecast runs: same blocks, same rhythm as the real panel. */
export function ForecastSkeleton() {
  return (
    <SkeletonGroup label="Simulating balloons for the night…">
      <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <Skeleton width="58%" height={28} />
        <SkeletonText lines={3} height={15} />
        <Skeleton width="72%" height={12} />
      </div>

      <SkeletonSection title="38%">
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <Skeleton width={64} height={28} />
          <SkeletonText lines={2} height={13} />
        </div>
        <Skeleton width={260} height={44} />
      </SkeletonSection>

      <SkeletonSection title="52%">
        <Skeleton height={10} />
        <Skeleton width="80%" height={13} />
      </SkeletonSection>

      <SkeletonSection title="66%">
        <Skeleton height={10} />
        <Skeleton width="90%" height={13} />
      </SkeletonSection>

      <SkeletonSection title="44%">
        {Array.from({ length: 4 }, (_, i) => (
          <div key={i} style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <Skeleton width={34} height={22} />
            <Skeleton width="45%" height={14} />
            <Skeleton width={96} height={12} style={{ marginLeft: "auto" }} />
          </div>
        ))}
      </SkeletonSection>
    </SkeletonGroup>
  );
}
