import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { defineConfig, devices } from '@playwright/test';

const useSystemChrome =
  !process.env.CI &&
  process.platform === 'win32' &&
  fs.existsSync('C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe');

const npmCmd = process.platform === 'win32' ? 'npm.cmd' : 'npm';
const backendPort = process.env.BACKEND_PORT || '8000';
const e2eDbPath = process.env.CLINICAL_SIM_DB || path.join(os.tmpdir(), 'bcs-live-e2e.sqlite');
const hasDistBuild = fs.existsSync('dist/index.html');
const frontendCommand = hasDistBuild
  ? `${npmCmd} run preview -- --host 127.0.0.1 --port 4173 --strictPort`
  : `${npmCmd} run dev -- --host 127.0.0.1 --port 4173`;

export default defineConfig({
  testDir: './e2e',
  timeout: 90_000,
  fullyParallel: false,
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  reporter: 'list',
  use: {
    baseURL: 'http://127.0.0.1:4173',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: process.env.CI ? 'retain-on-failure' : 'off',
    ...devices['Desktop Chrome'],
    ...(useSystemChrome ? { channel: 'chrome' } : {}),
  },
  webServer: [
    {
      command: (process.platform === 'win32' && fs.existsSync('.venv\\Scripts\\python.exe'))
        ? `.venv\\Scripts\\python.exe -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port ${backendPort}`
        : `python -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port ${backendPort}`,
      url: `http://127.0.0.1:${backendPort}/api/health`,
      reuseExistingServer: !process.env.CI,
      timeout: 180000,
      env: {
        ...process.env,
        APP_ENV: 'development',
        CLINICAL_SIM_DB: e2eDbPath,
        CORS_ORIGINS: 'http://127.0.0.1:4173',
      },
      stdout: 'pipe',
      stderr: 'pipe',
    },
    {
      command: frontendCommand,
      url: 'http://127.0.0.1:4173',
      reuseExistingServer: !process.env.CI,
      timeout: 180000,
      env: {
        ...process.env,
        BACKEND_PORT: backendPort,
        VITE_HTTPS: 'false',
      },
      stdout: 'pipe',
      stderr: 'pipe',
    },
  ],
});
