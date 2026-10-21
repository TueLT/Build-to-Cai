import { defineConfig } from '@playwright/test';
import base from './playwright.config';

// Diễn tập dự phòng provider (Spec 120 §6, C2): như E2E thường nhưng worker dùng model thật trỏ provider giả trên loopback
// (tools/e2e/fake_providers.py): OpenAI từ chối khóa, Anthropic trả lời. `npm run test:e2e:failover`.
const [backend, ...rest] = Array.isArray(base.webServer) ? base.webServer : [];

export default defineConfig({
  ...base,
  testDir: './tests/e2e-failover',
  webServer: [{ ...backend, env: { ...process.env, CAI_E2E_FAKE_PROVIDERS: '1' } as Record<string, string> }, ...rest],
});
