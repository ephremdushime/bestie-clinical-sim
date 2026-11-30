import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import basicSsl from '@vitejs/plugin-basic-ssl';

const isPlaywrightOrCI =
  Boolean(process.env.CI) ||
  process.env.VITE_HTTPS === 'false' ||
  process.argv.includes('127.0.0.1') ||
  process.argv.includes('4173');

const enableHttps = process.env.VITE_HTTPS === 'true' || !isPlaywrightOrCI;
const backendPort = process.env.BACKEND_PORT || '8000';
const apiTarget = process.env.VITE_API_TARGET || `http://127.0.0.1:${backendPort}`;
const wsTarget = apiTarget.replace(/^http/, 'ws');

export default defineConfig({
  plugins: [react(), ...(enableHttps ? [basicSsl()] : [])],
  server: {
    host: '0.0.0.0',
    port: 5173,
    proxy: {
      '/api': apiTarget,
      '/ws': {
        target: wsTarget,
        ws: true,
      },
    },
  },
  preview: {
    host: '0.0.0.0',
    port: 4173,
    proxy: {
      '/api': apiTarget,
      '/ws': {
        target: wsTarget,
        ws: true,
      },
    },
  },
});
