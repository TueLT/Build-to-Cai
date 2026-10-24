import { defineConfig } from '@playwright/test';
import base from './playwright.config';

// Tốc độ (Spec 140 D16, check E5): Core Web Vitals và ngân sách JS đo trên bản build production (`vite build` rồi
// `vite preview`, cùng proxy /api tới API E2E), không phải dev server (chưa minify, mỗi module một request).
// `npm run test:e2e:perf`. Backend như E2E thường (DB `cai_e2e` dựng lại, model scripted).
const npm = process.platform === 'win32' ? 'npm.cmd' : 'npm';
const apiPort = process.env.CAI_E2E_API_PORT ?? '8000';
const previewPort = process.env.CAI_E2E_PREVIEW_PORT ?? '4173';
const reuseServers = process.env.CAI_E2E_REUSE_SERVER === '1';
const [backend] = Array.isArray(base.webServer) ? base.webServer : [];

export default defineConfig({
  ...base,
  testDir: './tests/e2e-perf',
  timeout: 600_000,
  use: { ...base.use, baseURL: `http://127.0.0.1:${previewPort}` },
  webServer: [
    backend,
    {
      command: `${npm} run build --workspace @cai/web && ${npm} run preview --workspace @cai/web -- --port ${previewPort} --strictPort`,
      url: `http://127.0.0.1:${previewPort}`,
      env: { CAI_API_PROXY: `http://127.0.0.1:${apiPort}`, VITE_CAI_TEST_PERSONAS: '1' },
      reuseExistingServer: reuseServers,
      timeout: 300_000,
    },
  ],
});
