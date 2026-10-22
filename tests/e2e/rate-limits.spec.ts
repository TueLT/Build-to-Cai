import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page, type Route } from '@playwright/test';
import { signIn } from './support/ux';

/**
 * Spec 112 §7: người dùng thấy lỗi giới hạn tần suất bằng câu dễ hiểu, kèm thời gian chờ từ header `Retry-After`.
 * Backend E2E chạy với giới hạn mặc định (không chạm tới trong luồng thường); bộ đếm thật được kiểm ở
 * `backend/tests/integration/test_rate_limits.py`, ở đây response 429 được giả bằng `page.route` để kiểm phần web.
 */
function tooMany(code: string, retryAfter: number) {
  return (route: Route) => route.fulfill({
    status: 429, contentType: 'application/json', headers: { 'Retry-After': String(retryAfter) },
    body: JSON.stringify({ code, message: 'x', correlation_id: 'req-e2e-112', retryable: true }),
  });
}

async function expectNoAxeViolations(page: Page) {
  const scan = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa']).analyze();
  expect(scan.violations.map((violation) => violation.id)).toEqual([]);
}

test('giao việc khi tổ chức hết suất trong giờ: báo rõ và nói bao lâu nữa thử lại', { tag: ['@goal:B7'] }, async ({ page }, testInfo) => {
  await signIn(page, 'user-sample-manager');
  await page.route(/\/api\/v1\/conversations\/[^/]+\/messages$/, (route) => (
    route.request().method() === 'POST' ? tooMany('org_request_limit_reached', 754)(route) : route.continue()));
  const composer = page.getByRole('region', { name: 'Giao việc' });
  await composer.getByPlaceholder('Mô tả công việc cần giao').fill('Rà soát tồn kho kho A');
  await expect(composer.getByRole('button', { name: 'Giao việc' })).toBeEnabled();
  await composer.getByRole('button', { name: 'Giao việc' }).click();
  // Tin chưa gửi được ở lại trong hội thoại, kèm lý do và thời gian chờ.
  const pending = page.getByRole('article', { name: 'Tin nhắn đang gửi' });
  const reason = 'Tổ chức của bạn đã giao đủ số việc cho phép trong một giờ. Thử lại sau 13 phút.';
  await expect(pending.getByText(reason)).toBeVisible();
  // Chỉ một chỗ báo lỗi: không lặp lại ở cuối hội thoại.
  await expect(page.getByText(reason)).toHaveCount(1);
  await page.screenshot({ path: testInfo.outputPath('home-org-limit.png'), fullPage: true });
});

test('màn đăng nhập sau khi bị chặn vì quá nhiều lần đăng nhập', { tag: ['@goal:B7'] }, async ({ page }, testInfo) => {
  await page.addInitScript(() => {
    if (!window.localStorage.getItem('cai-language')) window.localStorage.setItem('cai-language', 'vi');
  });
  await page.goto('/login?error=rate_limited');
  await expect(page.getByTestId('signin-error')).toHaveText(
    'Có quá nhiều lần đăng nhập từ mạng này. Đợi khoảng 10 phút rồi thử lại.');
  await expectNoAxeViolations(page);
  await page.screenshot({ path: testInfo.outputPath('login-rate-limited.png'), fullPage: true });

  await page.evaluate(() => window.localStorage.setItem('cai-language', 'en'));
  await page.reload();
  await expect(page.getByTestId('signin-error')).toHaveText(
    'Too many sign-in attempts from this network. Wait about 10 minutes and try again.');
});

test('tạo tổ chức khi mạng này đã tạo đủ hôm nay: khóa form và nói đúng lý do', { tag: ['@goal:B7'] }, async ({ page }, testInfo) => {
  await page.addInitScript(() => {
    if (!window.localStorage.getItem('cai-language')) window.localStorage.setItem('cai-language', 'vi');
  });
  await page.route('**/api/v1/auth/signup', (route) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({
      email: 'lan.nguyen@example.test', display_name: 'Lan Nguyễn', available: true,
      templates: [{ entry_id: 'starter', category: 'general', agents: 1, skills: 3,
        title: { vi: 'Khởi đầu với trợ lý quản trị', en: 'Start with an admin assistant' },
        summary: { vi: 'Một trợ lý giúp bạn dựng đội agent.', en: 'One assistant that helps you build your agent team.' } }],
    }),
  }));
  await page.route('**/api/v1/auth/signup/orgs', tooMany('signup_rate_limited', 3600));
  await page.goto('/signup');
  await page.getByLabel('Tên tổ chức').fill('Trường thử');
  await page.getByRole('button', { name: 'Tạo tổ chức' }).click();
  await expect(page.getByTestId('signup-full')).toHaveText(
    'Mạng bạn đang dùng đã tạo đủ tổ chức mới hôm nay. Vui lòng thử lại vào ngày mai.');
  await expect(page.getByRole('button', { name: 'Tạo tổ chức' })).toBeDisabled();
  await expectNoAxeViolations(page);
  await page.screenshot({ path: testInfo.outputPath('signup-network-limit.png'), fullPage: true });
});
