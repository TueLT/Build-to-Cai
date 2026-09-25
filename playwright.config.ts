import { defineConfig, devices } from '@playwright/test';

const npm = process.platform === 'win32' ? 'npm.cmd' : 'npm';

// E2E Spec 011 §5: backend chạy CAI_ENV=test trên DB riêng (mặc định cai_e2e, dựng lại mỗi lần chạy),
// seed `_sample`/`_sample_b`, model scripted (không gọi OpenAI). Chi tiết: docs/development.md.
export default defineConfig({
  testDir: './tests/e2e',
  fullyParallel: false,
  forbidOnly: !!process.env.CI,
  retries: 0,
  // Các flow dùng chung một DB và worker; chạy tuần tự.
  workers: 1,
  timeout: 120_000,
  expect: { timeout: 20_000 },
  reporter: 'list',
  use: { baseURL: 'http://127.0.0.1:5173', trace: 'retain-on-failure' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], channel: process.env.PLAYWRIGHT_CHANNEL } }],
  webServer: [
    {
      // Dựng DB E2E + migrate + seed, rồi chạy API và worker (tools/e2e/start-backend.mjs).
      command: 'node tools/e2e/start-backend.mjs',
      url: 'http://127.0.0.1:8000/api/health',
      reuseExistingServer: false,
      timeout: 180_000,
    },
    {
      command: `${npm} run dev:web`,
      url: 'http://127.0.0.1:5173',
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
