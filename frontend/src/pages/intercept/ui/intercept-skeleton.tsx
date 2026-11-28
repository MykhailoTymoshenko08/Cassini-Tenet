import { Skeleton, SkeletonGroup, SkeletonSection, SkeletonText } from "@/shared/ui/skeleton";

/** Radar contact form while the night's forecast loads. */
export function InterceptSkeleton() {
  return (
    <SkeletonGroup label="Loading the forecast for the radar contact…">
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <Skeleton width="48%" height={28} />
          <Skeleton width={76} height={22} />
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(2, minmax(0, 1fr))", gap: 12 }}>
          {Array.from({ length: 4 }, (_, i) => (
            <div key={i} style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              <Skeleton width="50%" height={12} />
              <Skeleton height={44} />
            </div>
          ))}
        </div>
        <Skeleton width="40%" height={12} />
        <Skeleton height={6} />
        <Skeleton height={48} />
      </div>

      <SkeletonSection title="0">
        <SkeletonText lines={2} height={15} />
      </SkeletonSection>
    </SkeletonGroup>
  );
}

/** Narrowed zone and orders while /assimilate and /plan run. */
export function PlanSkeleton() {
  return (
    <SkeletonGroup label="Narrowing the zone and planning routes…">
      <SkeletonSection title="44%">
        <div style={{ display: "flex", alignItems: "baseline", gap: 12 }}>
          <Skeleton width={90} height={18} />
          <Skeleton width={110} height={28} />
        </div>
        <SkeletonText lines={2} height={13} />
      </SkeletonSection>
      <SkeletonSection title="22%">
        {Array.from({ length: 4 }, (_, i) => (
          <div key={i} style={{ display: "flex", alignItems: "center", gap: 12, padding: "6px 0" }}>
            <Skeleton width={34} height={22} />
            <div style={{ flex: 1, display: "flex", flexDirection: "column", gap: 6 }}>
              <Skeleton width="70%" height={16} />
              <Skeleton width="50%" height={12} />
            </div>
            <Skeleton width={36} height={18} />
          </div>
        ))}
      </SkeletonSection>
    </SkeletonGroup>
  );
}
