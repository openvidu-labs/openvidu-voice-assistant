import react from '@vitejs/plugin-react';
import { defineConfig } from 'vite';

export default defineConfig({
  plugins: [react()],
  // three.js makes one large chunk; fine for a local demo.
  build: { chunkSizeWarningLimit: 2500 },
  server: {
    port: 5173,
    proxy: { '/api': 'http://localhost:3000' },
  },
});
