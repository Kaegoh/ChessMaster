import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

// The backend runs separately; /api is proxied so the session cookie stays same origin
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '.', '');
  const target = env.VITE_API_URL || 'http://127.0.0.1:8000';
  const proxy = { '/api': { target, changeOrigin: false } };
  return {
    plugins: [react()],
    server: { port: 5173, proxy },
    preview: { port: 4173, proxy },
    test: { environment: 'node', include: ['src/**/*.test.ts'] },
  };
});
