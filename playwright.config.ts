import { defineConfig, devices } from '@playwright/test';

const npm = process.platform === 'win32' ? 'npm.cmd' : 'npm';

export default defineConfig({
  testDir: './tests/e2e',
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: 0,
  workers: 1,
  reporter: 'list',
  use: { baseURL: 'http://127.0.0.1:5173', trace: 'retain-on-failure' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], channel: process.env.PLAYWRIGHT_CHANNEL } }],
  webServer: [
    {
      command: 'uv run --directory backend uvicorn --factory api.main:create_app --host 127.0.0.1 --port 8000',
      url: 'http://127.0.0.1:8000/api/health',
      // CAI_ENV bắt buộc (API không có mặc định); E2E chạy như môi trường test.
      env: { CAI_ENV: process.env.CAI_ENV ?? 'test' },
      reuseExistingServer: false,
      timeout: 60000,
    },
    {
      command: `${npm} run dev:web`,
      url: 'http://127.0.0.1:5173',
      reuseExistingServer: false,
      timeout: 60000,
    },
  ],
});
