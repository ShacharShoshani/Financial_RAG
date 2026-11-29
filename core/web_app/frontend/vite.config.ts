import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The app calls the backend on the same origin (/api/...). In development the
// Vite server forwards those requests to the backend, so the browser never
// makes a cross-origin request and the backend needs no CORS entry for it.
// In Docker, nginx does the same forwarding (see nginx.conf).
const backendUrl = process.env.BACKEND_URL ?? "http://localhost:3000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": { target: backendUrl, changeOrigin: true },
    },
  },
  preview: {
    port: 4173,
    proxy: {
      "/api": { target: backendUrl, changeOrigin: true },
    },
  },
});
