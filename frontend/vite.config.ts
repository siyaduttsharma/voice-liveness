import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In dev, Vite (:5173) proxies REST + WebSocket traffic to FastAPI (:8000).
// In production FastAPI serves the built files itself, so everything is same-origin.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://localhost:8000",
      "/ws": { target: "ws://localhost:8000", ws: true },
    },
  },
  build: { outDir: "dist", sourcemap: false },
});
