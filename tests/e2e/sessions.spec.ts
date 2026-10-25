import { execFileSync } from 'node:child_process';
import { resolve } from 'node:path';
import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';

/**
 * Spec 112 §4 (north-star ST-5): trang Phiên đăng nhập của phiên Google. E2E không có đăng nhập Google thật nên phiên được
 * chèn thẳng vào DB E2E (tools/e2e/seed_session.py, khóa phiên ngẫu nhiên của lần chạy); trình duyệt mang cookie
 * `cai_session` như sau khi đăng nhập. Người `user-sample-manager` của `_sample` (org-sample), User-Agent tổng hợp.
 */
const repoRoot = resolve(__dirname, '..', '..');
const ORG = 'org-sample';
const MANAGER = 'user-sample-manager';
const WEB_URL = `http://127.0.0.1:${process.env.CAI_E2E_WEB_PORT ?? '5173'}`;
const WINDOWS = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36';
const IPHONE = 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 Safari/604.1';
const MAC = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 14_6) Gecko/20100101 Firefox/131.0';

function seedSession(userAgent: string, ipHint?: string): string {
  const args = ['run', '--directory', 'backend', 'python', '../tools/e2e/seed_session.py', ORG, MANAGER, userAgent];
  if (ipHint) args.push(ipHint);
  return execFileSync('uv', args, { cwd: repoRoot, encoding: 'utf8' }).trim().split('\n').pop()!;
}

async function openAsGoogleSession(page: Page, token: string): Promise<void> {
  await page.context().addCookies([{ name: 'cai_session', value: token, url: WEB_URL, httpOnly: true }]);
  await page.addInitScript(() => {
    if (!window.localStorage.getItem('cai-language')) window.localStorage.setItem('cai-language', 'vi');
  });
  await page.goto('/settings/sessions');
  await expect(page.getByRole('heading', { name: 'Phiên đăng nhập' })).toBeVisible();
}

test('xem thiết bị đang đăng nhập, đăng xuất một thiết bị, mọi thiết bị khác, rồi thiết bị này @ns:ST-5', { tag: ['@goal:B5'] }, async ({ page }, testInfo) => {
  const own = seedSession(WINDOWS, '203.0.113.0/24');
  seedSession(IPHONE, '198.51.100.0/24');
  seedSession(MAC);
  await openAsGoogleSession(page, own);

  const list = page.getByRole('list', { name: 'Danh sách phiên đăng nhập' });
  const current = list.getByRole('listitem', { name: 'Chrome trên Windows (Thiết bị này)' });
  await expect(current).toContainText('Đang dùng');
  await expect(current).toContainText('mạng 203.0.113.0/24');
  await expect(list.getByRole('listitem').first()).toHaveAccessibleName('Chrome trên Windows (Thiết bị này)');
  const phone = list.getByRole('listitem', { name: 'Safari trên iOS' });
  await expect(phone).toContainText('mạng 198.51.100.0/24');
  await expect(list.getByRole('listitem', { name: 'Firefox trên macOS' })).toBeVisible();
  await expect(page.getByText(/Phiên không dùng quá .+ hoặc đủ 7 ngày/)).toBeVisible();
  // Mục nằm trong nhóm Cá nhân của Cài đặt.
  await expect(page.getByRole('navigation', { name: 'Mục cài đặt' }).getByRole('link', { name: 'Phiên đăng nhập' }))
    .toHaveAttribute('aria-current', 'page');
  // Cổng axe như a11y.spec.ts (Spec 140 D15): không lỗi serious/critical; trang cần phiên Google nên quét ở đây.
  const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
  expect(axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => v.id)).toEqual([]);
  await page.screenshot({ path: testInfo.outputPath('1-list.png'), fullPage: true });

  await phone.getByRole('button', { name: 'Đăng xuất Safari trên iOS' }).click();
  const confirmOne = page.getByRole('dialog', { name: 'Đăng xuất thiết bị này?' });
  await expect(confirmOne).toContainText('phải đăng nhập lại bằng Google');
  await page.waitForTimeout(400);  // hộp thoại mở xong rồi mới quét và chụp
  const dialogAxe = await new AxeBuilder({ page }).include('[role="dialog"]').withTags(['wcag2a', 'wcag2aa']).analyze();
  expect(dialogAxe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => v.id)).toEqual([]);
  await page.screenshot({ path: testInfo.outputPath('2-confirm.png'), fullPage: true });
  await confirmOne.getByRole('button', { name: 'Đăng xuất' }).click();
  await expect(page.getByText('Đã đăng xuất thiết bị đó.')).toBeVisible();
  await expect(phone).toHaveCount(0);

  await page.getByRole('button', { name: 'Đăng xuất mọi thiết bị khác' }).click();
  const confirmOthers = page.getByRole('dialog', { name: 'Đăng xuất mọi thiết bị khác?' });
  await expect(confirmOthers).toContainText('1 thiết bị khác sẽ phải đăng nhập lại');
  await confirmOthers.getByRole('button', { name: 'Đăng xuất' }).click();
  await expect(page.getByText('Đã đăng xuất 1 thiết bị khác.')).toBeVisible();
  await expect(list.getByRole('listitem')).toHaveCount(1);
  await expect(page.getByRole('button', { name: 'Đăng xuất mọi thiết bị khác' })).toHaveCount(0);
  await expect(confirmOthers).toBeHidden();
  await page.screenshot({ path: testInfo.outputPath('3-only-this-device.png'), fullPage: true });

  await current.getByRole('button', { name: 'Đăng xuất Chrome trên Windows' }).click();
  const confirmCurrent = page.getByRole('dialog', { name: 'Đăng xuất khỏi trình duyệt này?' });
  await confirmCurrent.getByRole('button', { name: 'Đăng xuất' }).click();
  await expect(page).toHaveURL(/\/login/);
  await expect(page.getByRole('button', { name: 'Chọn người dùng mẫu' })).toBeVisible();
  // Cookie cũ không còn dùng được.
  const me = await page.request.get('/api/v1/auth/me', { headers: { Cookie: `cai_session=${own}` } });
  expect(me.status()).toBe(401);
});

test('người mẫu không thấy mục Phiên đăng nhập', async ({ page }) => {
  await page.goto('/login');
  await page.getByRole('button', { name: 'Chọn người dùng mẫu' }).click();
  await page.locator(`[role="option"][data-value="${MANAGER}"]`).click();
  await page.getByRole('button', { name: 'Vào bằng người mẫu' }).click();
  await expect(page.locator('main#main')).toBeVisible();
  await page.goto('/settings/profile');
  const nav = page.getByRole('navigation', { name: 'Mục cài đặt' });
  await expect(nav.getByRole('link', { name: 'Hồ sơ' })).toBeVisible();
  await expect(nav.getByRole('link', { name: 'Phiên đăng nhập' })).toHaveCount(0);
});
