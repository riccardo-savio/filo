/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";

// Override when :8000 is taken by another local service.
const backendPort = process.env.FILO_BACKEND_PORT ?? "8000";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "src"),
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
  },
  server: {
    port: 5173,
    // 127.0.0.1, not localhost: uvicorn binds IPv4 only, and Node resolves
    // localhost to ::1 first — which another local service (e.g. a Docker
    // container publishing [::]:8000) can answer instead.
    proxy: {
      "/api": `http://127.0.0.1:${backendPort}`,
      "/ws": {
        target: `ws://127.0.0.1:${backendPort}`,
        ws: true,
      },
    },
  },
});
