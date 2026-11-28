import { setWorkerUrl } from "maplibre-gl";
// The worker is self-contained (no imports), so Vite can serve and emit it as a plain file.
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";

/*
 * MapLibre builds its worker URL as "./maplibre-gl-worker.mjs" next to its own module.
 * Vite moves maplibre-gl into .vite/deps (dev) or a hashed chunk (build), where that file
 * doesn't exist, so the map fails with "Worker failed to load" and stays blank.
 * Point it at the real file instead. Must run before the first map is created.
 */
setWorkerUrl(workerUrl);
