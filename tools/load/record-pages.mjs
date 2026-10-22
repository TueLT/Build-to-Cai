// Ghi lời gọi API của bản build production của web app theo từng trang, cho bộ trang của kiểm tải A7 (Spec 150 §1).
//
// Cần stack kiểm tải đang chạy và bản build web có người mẫu (docs/development.md, "Kiểm tải A7"):
//   npm run test:load -- --orgs 3 --serve
//   VITE_CAI_TEST_PERSONAS=1 npm run build && CAI_API_PROXY=http://127.0.0.1:8100 npm run preview -w apps/web
//   node tools/load/record-pages.mjs [file JSON, mặc định .local/load/pages.json] [URL web, mặc định http://127.0.0.1:4173]
//
// Đăng nhập là trưởng vận hành của org đầu (`user-load-001-manager`), gửi một yêu cầu cho agent điều phối, chờ kết quả,
// rồi mở Công việc, Thành viên, Kết nối, hội thoại vừa xem, trang chính và tải lại trang. In số lời gọi mỗi lượt để so với
// `PAGES`, `WATCH` và `AFTER_RUN` của tools/load/run.py; lời gọi trả 4xx/5xx ghi riêng (lời gọi dò quyền trả 403 là tải
// thật, giữ trong bộ trang).
import { mkdirSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { chromium } from '@playwright/test';

const out = resolve(process.argv[2] ?? '.local/load/pages.json');
const baseURL = process.argv[3] ?? 'http://127.0.0.1:4173';
const USER = 'user-load-001-manager';
const AGENT = 'sample-orchestrator';

// PLAYWRIGHT_CHROMIUM_EXECUTABLE như playwright.config.ts (container cloud: /opt/pw-browsers/chromium).
const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined });
const context = await browser.newContext({ baseURL, viewport: { width: 1280, height: 860 } });
const page = await context.newPage();
const calls = {};
const failed = {};
let phase = 'login';

const route = (url) => url.pathname
  .replace(/\/(conv|req|run|msg|task|src|prop|tcr|art|asg|thr)_[A-Za-z0-9_-]+/g, '/{id}')
  .replace(/\/agents\/(?!creation-options)[a-z0-9-]+\/configuration/, '/agents/{agent}/configuration');

page.on('request', (request) => {
  const url = new URL(request.url());
  if (!url.pathname.startsWith('/api/')) return;
  const query = url.search ? ` ?${[...url.searchParams.keys()].join('&')}` : '';
  const key = `${request.method()} ${route(url)}${query}`;
  const tally = (calls[phase] ??= {});
  tally[key] = (tally[key] ?? 0) + 1;
});
page.on('response', (response) => {
  const url = new URL(response.url());
  if (!url.pathname.startsWith('/api/') || response.status() < 400) return;
  const key = `${phase}: ${response.status()} ${response.request().method()} ${route(url)}`;
  failed[key] = (failed[key] ?? 0) + 1;
});

// Chuyển trang trong app như bấm link (không tải lại khung app), rồi chờ các lời gọi của trang xong.
async function go(name, path, settle = 3000) {
  phase = name;
  await page.evaluate((to) => { history.pushState({}, '', to); dispatchEvent(new PopStateEvent('popstate')); }, path);
  await page.waitForTimeout(settle);
}

await page.goto('/login');
await page.getByRole('button', { name: 'Chọn người dùng mẫu' }).click();
await page.locator(`[role="option"][data-value="${USER}"]`).click();
phase = 'landing';
await page.getByRole('button', { name: 'Vào bằng người mẫu' }).click();
await page.getByRole('button', { name: /^Tài khoản:/ }).waitFor();
await page.waitForTimeout(4000);

phase = 'send';
const row = page.getByRole('region', { name: 'Agent & cuộc trò chuyện' }).locator(`[data-agent-id="${AGENT}"]`).first();
if ((await row.getAttribute('aria-expanded')) !== 'true') await row.click();
await page.locator(`[data-agent-threads="${AGENT}"]`)
  .getByRole('button', { name: 'Cuộc trò chuyện mới', exact: true }).click();
const box = page.getByRole('combobox', { name: 'Nhập yêu cầu gửi cho agent…' });
await box.fill('LOAD-A7: tổng hợp đơn xuất trễ kho-a (ghi lời gọi của trang)');
await box.press('Enter');
await page.waitForURL(/\/conversations\/(?!new)[^/]+$/);
const conversationPath = new URL(page.url()).pathname;
const sentAt = Date.now();
await page.getByText('Kết luận kiểm tải', { exact: false }).first().waitFor({ timeout: 120000 });
const runSeconds = (Date.now() - sentAt) / 1000;
phase = 'after-run';
await page.waitForTimeout(4000);

await go('tasks', '/tasks');
await go('members', '/members');
await go('connections', '/connections');
await go('conversation-open', conversationPath);
await go('workspace', '/workspace');
phase = 'reload';
await page.reload();
await page.getByRole('button', { name: /^Tài khoản:/ }).waitFor();
await page.waitForTimeout(4000);
await browser.close();

mkdirSync(dirname(out), { recursive: true });
writeFileSync(out, `${JSON.stringify({ baseURL, conversationPath, runSeconds, calls, failed }, null, 2)}\n`);
for (const [name, tally] of Object.entries(calls)) {
  const total = Object.values(tally).reduce((sum, count) => sum + count, 0);
  console.log(`\n${name}: ${total} lời gọi`);
  for (const [key, count] of Object.entries(tally).sort(([a], [b]) => a.localeCompare(b))) console.log(`  ${count}  ${key}`);
}
console.log(`\nLỗi 4xx/5xx theo lượt: ${JSON.stringify(failed, null, 2)}`);
console.log(`Run xong sau ${runSeconds.toFixed(1)} s; ghi ở ${out}`);
