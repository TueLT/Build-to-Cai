import { defineConfig, devices } from '@playwright/test';

const npm = process.platform === 'win32' ? 'npm.cmd' : 'npm';
// Cổng API/web của E2E; mặc định 8000/5173, đổi qua env khi các cổng này đang bận (docs/development.md).
const apiPort = process.env.CAI_E2E_API_PORT ?? '8000';
const webPort = process.env.CAI_E2E_WEB_PORT ?? '5173';
// CAI_E2E_REUSE_SERVER=1: dùng backend/web E2E đang chạy sẵn (sửa một spec rồi chạy lại nhanh); DB không dựng lại nên
// chỉ dùng khi lặp trên một spec, lần chạy đầy đủ luôn để Playwright tự bật server.
const reuseServers = process.env.CAI_E2E_REUSE_SERVER === '1';

// E2E Spec 011 §5: backend chạy CAI_ENV=test trên DB riêng (mặc định cai_e2e, dựng lại mỗi lần chạy),
// seed Template fixture test `_sample`/`_sample_b`/`_sample_debate` (backend/tests/fixtures), model scripted (không gọi
// OpenAI). Chi tiết: docs/development.md.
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
  // PLAYWRIGHT_CHROMIUM_EXECUTABLE: Chromium cài sẵn khác phiên bản Playwright (container cloud: /opt/pw-browsers/chromium).
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'], channel: process.env.PLAYWRIGHT_CHANNEL,
    launchOptions: { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined } } }],
  webServer: [
    {
      // Dựng DB E2E + migrate + seed, rồi chạy API và worker (tools/e2e/start-backend.mjs).
      command: 'node tools/e2e/start-backend.mjs',
      url: `http://127.0.0.1:${apiPort}/api/health`,
      reuseExistingServer: reuseServers,
      timeout: 180_000,
    },
    {
      command: `${npm} run dev --workspace @cai/web -- --port ${webPort} --strictPort`,
      url: `http://127.0.0.1:${webPort}`,
      // Vite proxy /api tới API E2E (vite.config.ts đọc CAI_API_PROXY). VITE_CAI_TEST_PERSONAS=1: màn đăng nhập có
      // thêm người của Template fixture test (apps/web/src/api/testPersonas.ts); sản phẩm chỉ có admin của org-new.
      env: { CAI_API_PROXY: `http://127.0.0.1:${apiPort}`, VITE_CAI_TEST_PERSONAS: '1' },
      reuseExistingServer: reuseServers,
      timeout: 60_000,
    },
  ],
});
