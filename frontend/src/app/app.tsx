import { lazy, Suspense } from "react";
import { LandingPage } from "@/pages/landing";
import { routes, useRoute } from "@/shared/lib/router";
import { ConsoleSkeleton } from "@/widgets/console-layout";
import { ErrorBoundary } from "./error-boundary";
import { loadConsole, loadForecast } from "./routes";

/*
 * The landing page ships alone: React, the router and the landing itself.
 * The console (TanStack Query, the API client, MapLibre, one chunk per mode)
 * loads on first visit.
 */
const Console = lazy(loadConsole);

/** Warm the console chunks when the visitor shows intent (hover, focus, touch on the link). */
const prefetchConsole = () => {
  void loadConsole();
  void loadForecast();
};

const CONSOLE_ROUTES: string[] = [routes.forecast, routes.intercept, routes.analytics, routes.report];

function Router() {
  const route = useRoute();
  if (!CONSOLE_ROUTES.includes(route)) return <LandingPage onConsoleIntent={prefetchConsole} />;
  return (
    <Suspense fallback={<ConsoleSkeleton />}>
      <Console route={route} />
    </Suspense>
  );
}

export function App() {
  return (
    <ErrorBoundary>
      <Router />
    </ErrorBoundary>
  );
}
