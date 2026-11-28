type NavigatorHints = Navigator & {
  deviceMemory?: number;
  connection?: { saveData?: boolean; effectiveType?: string };
};

/**
 * Weak or constrained device: few cores, little memory, data saver or a slow network.
 * Such devices get the "lite" landing: everything still animates in once, but the
 * endless loops on the maps (radar ping, marching dashes, pulsing) and the hover lift are off.
 */
export function isLowEndDevice(): boolean {
  const nav = navigator as NavigatorHints;
  if (nav.connection?.saveData) return true;
  if (/2g$/.test(nav.connection?.effectiveType ?? "")) return true;
  if ((nav.deviceMemory ?? 8) <= 4) return true;
  if ((nav.hardwareConcurrency ?? 8) <= 4) return true;
  return false;
}
