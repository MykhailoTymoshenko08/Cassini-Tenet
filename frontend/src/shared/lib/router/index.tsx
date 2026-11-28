import { useSyncExternalStore, type AnchorHTMLAttributes } from "react";

/**
 * Minimal hash router: "#/forecast" → "/forecast". Hash routing works on any
 * static host without server rewrites.
 */
export const routes = {
  landing: "/",
  forecast: "/forecast",
  intercept: "/intercept",
  analytics: "/analytics",
  report: "/report",
} as const;

export type RoutePath = (typeof routes)[keyof typeof routes];

function readPath(): string {
  const hash = window.location.hash.replace(/^#/, "");
  if (!hash.startsWith("/")) return "/";
  return hash.split("?")[0] ?? "/";
}

function subscribe(onChange: () => void) {
  window.addEventListener("hashchange", onChange);
  return () => window.removeEventListener("hashchange", onChange);
}

export function useRoute(): string {
  return useSyncExternalStore(subscribe, readPath, () => "/");
}

export function navigate(path: RoutePath) {
  window.location.hash = path;
  window.scrollTo(0, 0);
}

export function hrefFor(path: RoutePath): string {
  return `#${path}`;
}

type LinkProps = Omit<AnchorHTMLAttributes<HTMLAnchorElement>, "href"> & { to: RoutePath };

export function Link({ to, ...rest }: LinkProps) {
  return <a href={hrefFor(to)} {...rest} />;
}
