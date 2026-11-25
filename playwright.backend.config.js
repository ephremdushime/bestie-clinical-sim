import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { defineConfig, devices } from '@playwright/test';

const useSystemChrome =
  !process.env.CI &&
  process.platform === 'win32' &&
  fs.existsSync('C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe');

const npmCmd = process.platform === 'win32' ? 'npm.cmd' : 'npm';
const hasDistBuild = fs.existsSync('dist/index.html');
const frontendCommand = hasDistBuild
  ? `${npmCmd} run preview -- --host 127.0.0.1 --port 4173 --strictPort`
  : `${npmCmd} run dev -- --host 127.0.0.1 --port 4173`;

export default defineConfig({
  testDir: './e2e',
  timeout: 60_000,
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
        ? '.venv\\Scripts\\python.exe -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8000'
        : 'python -m uvicorn main:app --app-dir backend --host 127.0.0.1 --port 8000',
      url: 'http://127.0.0.1:8000/api/health',
      reuseExistingServer: !process.env.CI,
      timeout: 120000,
      env: {
        APP_ENV: 'development',
        CLINICAL_SIM_DB: path.join(os.tmpdir(), 'bcs-live-e2e.sqlite'),
        CORS_ORIGINS: 'http://127.0.0.1:4173',
      },
    },
    {
      command: frontendCommand,
      url: 'http://127.0.0.1:4173',
      reuseExistingServer: !process.env.CI,
      timeout: 120000,
    },
  ],
});
