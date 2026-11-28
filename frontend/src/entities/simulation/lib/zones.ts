import type { ContourCollection, LandcoverClass, LandcoverShares } from "@/shared/api";
import { bboxOfArea, type BBox } from "@/shared/lib/geo";

export function contourArea(contours: ContourCollection, level: number): number | undefined {
  return contours.features.find((f) => f.properties.level === level)?.properties.area_km2;
}

/** Bounds of the widest contour, for fitting the map. */
export function contoursBBox(contours: ContourCollection): BBox | null {
  const widest = [...contours.features].sort((a, b) => b.properties.level - a.properties.level)[0];
  return widest ? bboxOfArea(widest.geometry) : null;
}

const LANDCOVER: Record<LandcoverClass, { label: string; color: string }> = {
  agricultural: { label: "Fields", color: "var(--color-lc-agricultural)" },
  forest: { label: "Forest", color: "var(--color-lc-forest)" },
  urban: { label: "Built-up", color: "var(--color-lc-urban)" },
  wetland: { label: "Wetland", color: "var(--color-lc-wetland)" },
  water: { label: "Water", color: "var(--color-lc-water)" },
  other: { label: "Other", color: "var(--color-lc-other)" },
};

/** Land-cover shares as bar items, largest first, "Other" last, empty classes dropped. */
export function landcoverItems(shares: LandcoverShares) {
  return (Object.keys(LANDCOVER) as LandcoverClass[])
    .map((key) => ({ key, share: shares[key], ...LANDCOVER[key] }))
    .filter((i) => i.share > 0.005)
    .sort((a, b) => (a.key === "other" ? 1 : b.key === "other" ? -1 : b.share - a.share));
}

/** "forest", "fields"… for prose. */
export function dominantLandcover(shares: LandcoverShares): string {
  const top = landcoverItems(shares).filter((i) => i.key !== "other")[0];
  return top ? top.label.toLowerCase() : "open land";
}
