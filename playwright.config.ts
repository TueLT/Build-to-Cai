import { defineConfig, devices } from '@playwright/test';

const npm = process.platform === 'win32' ? 'npm.cmd' : 'npm';
// Cổng API/web của E2E; mặc định 8000/5173, đổi qua env khi các cổng này đang bận (docs/development.md).
const apiPort = process.env.CAI_E2E_API_PORT ?? '8000';
const webPort = process.env.CAI_E2E_WEB_PORT ?? '5173';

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
  use: { baseURL: `http://127.0.0.1:${webPort}`, trace: 'retain-on-failure' },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], channel: process.env.PLAYWRIGHT_CHANNEL } }],
  webServer: [
    {
      // Dựng DB E2E + migrate + seed, rồi chạy API và worker (tools/e2e/start-backend.mjs).
      command: 'node tools/e2e/start-backend.mjs',
      url: `http://127.0.0.1:${apiPort}/api/health`,
      reuseExistingServer: false,
      timeout: 180_000,
    },
    {
      // Vite của workspace web, cổng webPort; proxy `/api` sang API E2E (CAI_API_PROXY, vite.config.ts).
      command: `${npm} run dev --workspace @cai/web -- --port ${webPort}`,
      env: { ...process.env, CAI_API_PROXY: `http://127.0.0.1:${apiPort}` } as Record<string, string>,
      url: `http://127.0.0.1:${webPort}`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
