/** Chunk loaders for the console; also used to warm a chunk before navigation. */
export const loadConsole = () => import("./console");
export const loadForecast = () => import("@/pages/forecast");
export const loadIntercept = () => import("@/pages/intercept");
export const loadAnalytics = () => import("@/pages/analytics");
export const loadReport = () => import("@/pages/report");
