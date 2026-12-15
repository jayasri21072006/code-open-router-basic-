import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// Dev server port 5173 matches the backend CORS default (FRONTEND_ORIGIN,
// ARCHITECTURE.md §9.1). The API base URL is configured separately via
// VITE_API_BASE_URL (see src/services/api.ts) — no keys ever live here.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
  },
  preview: {
    port: 4173,
  },
});
