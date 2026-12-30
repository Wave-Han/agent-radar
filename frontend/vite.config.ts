import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

export default defineConfig({
  plugins: [react()],
  server: {
    // Dev proxy: backend runs on 8000, Vite dev server on 5173.
    proxy: {
      "/api": "http://127.0.0.1:8000",
      "/chat": "http://127.0.0.1:8000",
      "/brief": "http://127.0.0.1:8000",
    },
  },
  test: { environment: "node", globals: true },
});
