import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// In development the backend runs on its default port: uv run og-coder --no-browser
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: { '/api': 'http://127.0.0.1:8765' },
  },
})
