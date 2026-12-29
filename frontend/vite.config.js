import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  server: {
    port: 3000,
    strictPort: true,
    proxy: {
      '/demo': 'http://localhost:8000',
      '/oauth': 'http://localhost:8000',
      '/integrations': 'http://localhost:8000',
      '/health': 'http://localhost:8000',
    },
  },
});
