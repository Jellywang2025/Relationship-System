import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": { target: process.env.APP_DEV_BACKEND ?? "http://127.0.0.1:8000" },
    },
  },
  build: {
    outDir: process.env.APP_FRONTEND_DIR ?? "dist",
    emptyOutDir: false,
  },
  test: {
    include: ["src/**/*.test.ts"],
  },
});
