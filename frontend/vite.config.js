import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev proxy sends /api to the local Django server so there are no CORS
// surprises in development. In production set VITE_API_BASE to the deployed
// backend URL (see src/api.js).
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
});
