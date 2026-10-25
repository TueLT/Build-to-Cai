import { defineConfig, devices } from '@playwright/test';
import base from './playwright.config';
import type { UiLanguage } from './tests/e2e/support/journey';

// Check E2 của plan production: hành trình J1–J8 (test gắn `@goal:J<n>`) ở tiếng Việt và tiếng Anh, desktop và điện thoại.
// `npm run test:e2e:journeys` (tools/e2e/journeys.mjs) chạy từng project một lần, mỗi lần trên DB E2E mới, vì hành trình
// ghi dữ liệu (vd J4 đếm đúng một lần gọi tool ghi). Chạy một project: `npx playwright test -c playwright.journeys.config.ts
// --project=en-phone`.
// Chạy nhiều project trong một lần (cùng một DB, vd khi sửa một spec) thì J1 tạo một org mỗi project từ cùng IP loopback:
// nới giới hạn org tự đăng ký mỗi IP mỗi ngày (mặc định 3, Spec 112 §7) để lần thứ tư không bị chặn.
// Hành trình có bản riêng cho từng cỡ màn hình (vd J8: chuột và panel cạnh hội thoại trên desktop, chạm và bàn phím ảo
// trên điện thoại): tag `@desktop-only` hoặc `@phone-only`, project cỡ kia bỏ qua test đó.
const [backend, ...rest] = Array.isArray(base.webServer) ? base.webServer : [];
const launch = {
  channel: process.env.PLAYWRIGHT_CHANNEL,
  launchOptions: { executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined },
};
const desktop = { grepInvert: /@phone-only/, use: { ...devices['Desktop Chrome'], ...launch } };
const phone = { grepInvert: /@desktop-only/, use: { ...devices['Pixel 7'], ...launch } };

export default defineConfig<{ uiLanguage: UiLanguage }>({
  ...base,
  grep: /@goal:J\d/,
  webServer: [{ ...backend, env: { ...process.env, CAI_SIGNUP_PER_IP_PER_DAY: '20' } as Record<string, string> }, ...rest],
  projects: [
    { name: 'vi-desktop', ...desktop, use: { ...desktop.use, uiLanguage: 'vi' } },
    { name: 'en-desktop', ...desktop, use: { ...desktop.use, uiLanguage: 'en' } },
    { name: 'vi-phone', ...phone, use: { ...phone.use, uiLanguage: 'vi' } },
    { name: 'en-phone', ...phone, use: { ...phone.use, uiLanguage: 'en' } },
  ],
});
