import { fileURLToPath, URL } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");

  return {
    plugins: [react()],
    resolve: {
      alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
    },
    optimizeDeps: {
      // MapLibre loads its Web Worker from a file next to its own module. Pre-bundling moves the
      // module into .vite/deps, where that file doesn't exist, and can leave two copies of the
      // library on the page. Serve it as is; it is already a single ESM file.
      exclude: ["maplibre-gl"],
    },
    server: {
      port: 5173,
      proxy: {
        // FastAPI backend: uv run uvicorn api.main:app --reload
        "/api": env.VITE_API_PROXY_TARGET ?? "http://localhost:8000",
      },
    },
  };
});
