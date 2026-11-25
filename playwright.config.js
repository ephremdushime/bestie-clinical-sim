import fs from 'node:fs';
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
  testDir: './tests/browser',
  timeout: 60_000,
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 1 : 0,
  reporter: 'list',
  use: {
    baseURL: 'http://127.0.0.1:4173',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    ...devices['Desktop Chrome'],
    ...(useSystemChrome ? { channel: 'chrome' } : {}),
  },
  webServer: {
    command: frontendCommand,
    url: 'http://127.0.0.1:4173',
    reuseExistingServer: !process.env.CI,
    timeout: 60_000,
  },
});
