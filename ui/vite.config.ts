import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The built assets are served by the FastAPI control plane at "/", so the
// relative base keeps deep links working behind any mount point.
export default defineConfig({
  plugins: [react()],
  base: "./",
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
});
