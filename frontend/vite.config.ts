import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

// Dev proxy: the browser calls /api on the Vite origin, so no CORS setup is needed.
const backend = process.env.BACKEND_URL || "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [vue()],
  server: {
    host: true,
    port: 5173,
    proxy: { "/api": backend },
  },
});
