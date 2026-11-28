const DEFAULT_MAP_STYLE_URL = "https://tiles.openfreemap.org/styles/dark";

export const env = {
  /** Empty string = same origin; the Vite dev server proxies /api to the backend. */
  apiBaseUrl: import.meta.env.VITE_API_BASE_URL ?? "",
  mapStyleUrl: import.meta.env.VITE_MAP_STYLE_URL || DEFAULT_MAP_STYLE_URL,
} as const;
