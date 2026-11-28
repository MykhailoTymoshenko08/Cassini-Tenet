import { lazy, Suspense } from "react";
import { routes } from "@/shared/lib/router";
import { ConsoleSkeleton } from "@/widgets/console-layout";
import { QueryProvider } from "./providers";
import { loadAnalytics, loadForecast, loadIntercept } from "./routes";

const ForecastPage = lazy(() => loadForecast().then((m) => ({ default: m.ForecastPage })));
const InterceptPage = lazy(() => loadIntercept().then((m) => ({ default: m.InterceptPage })));
const AnalyticsPage = lazy(() => loadAnalytics().then((m) => ({ default: m.AnalyticsPage })));

/** The operator console: its own chunk, with the API cache and one chunk per mode. */
export default function Console({ route }: { route: string }) {
  return (
    <QueryProvider>
      <Suspense fallback={<ConsoleSkeleton />}>
        {route === routes.intercept ? <InterceptPage /> : route === routes.analytics ? <AnalyticsPage /> : <ForecastPage />}
      </Suspense>
    </QueryProvider>
  );
}
