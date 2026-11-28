import { Skeleton, SkeletonGroup, SkeletonSection, SkeletonText } from "@/shared/ui/skeleton";

/** Whole find-analysis panel while the night's finds load. */
export function AnalyticsSkeleton() {
  return (
    <SkeletonGroup label="Loading the night’s finds…">
      <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <Skeleton width="62%" height={28} />
          <Skeleton width={76} height={22} />
        </div>
        <Skeleton width="70%" height={14} />
        <Skeleton width="85%" height={12} />
      </div>
      <BacktrackSkeleton />
      <ScoreSkeleton />
      <SkeletonSection title="50%">
        {Array.from({ length: 5 }, (_, i) => (
          <div key={i} style={{ display: "flex", gap: 12, padding: "4px 0" }}>
            <Skeleton width="48%" height={14} />
            <Skeleton width="24%" height={12} />
            <Skeleton width={28} height={12} style={{ marginLeft: "auto" }} />
          </div>
        ))}
      </SkeletonSection>
    </SkeletonGroup>
  );
}

/** Share in Belarus and the launch areas while /backtrack runs. */
export function BacktrackSkeleton() {
  return (
    <>
      <SkeletonSection title="0">
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <Skeleton width={64} height={28} />
          <SkeletonText lines={2} height={13} />
        </div>
      </SkeletonSection>
      <SkeletonSection title="54%">
        {Array.from({ length: 3 }, (_, i) => (
          <div key={i} style={{ display: "flex", alignItems: "center", gap: 12, padding: "6px 0" }}>
            <Skeleton width={26} height={26} round />
            <div style={{ flex: 1, display: "flex", flexDirection: "column", gap: 6 }}>
              <Skeleton width="55%" height={16} />
              <Skeleton width="70%" height={12} />
            </div>
            <Skeleton width={40} height={18} />
          </div>
        ))}
      </SkeletonSection>
    </>
  );
}

/** "How the forecast did that night" while /validate runs. */
export function ScoreSkeleton() {
  return (
    <SkeletonSection title="64%">
      <SkeletonText lines={2} height={12} />
      {Array.from({ length: 2 }, (_, i) => (
        <div key={i} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <Skeleton width="40%" height={14} />
          <Skeleton height={8} />
          <Skeleton width="80%" height={8} />
        </div>
      ))}
    </SkeletonSection>
  );
}
