import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// In the browser (no Tauri), /api is proxied to a backend started manually
// (see README: it needs EXTRA_ALLOWED_ORIGINS=http://localhost:5173).
// changeOrigin rewrites Host to 127.0.0.1:8000, which the backend requires.
const backend = { target: "http://127.0.0.1:8000", changeOrigin: true };

export default defineConfig({
  plugins: [react(), tailwindcss()],
  clearScreen: false,
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": backend,
      "/health": backend,
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
