import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// Dev server proxies the API/WebSocket straight through to the FastAPI backend
// (run separately with `uv run uvicorn dashboard.backend.main:app --reload`) so this
// stays a pure frontend dev server with no backend code duplicated here. `ws: true`
// is required for the `/api/training/stream` WebSocket to proxy correctly.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        ws: true,
      },
    },
  },
})
